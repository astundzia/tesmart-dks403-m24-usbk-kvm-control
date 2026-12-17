// SPDX-License-Identifier: MIT
'use strict'

const assert = require('node:assert/strict')
const { spawn } = require('node:child_process')
const { once } = require('node:events')
const { appendFile, copyFile, mkdir, mkdtemp, rm, writeFile } = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const { createInterface } = require('node:readline')
const test = require('node:test')
const { KvmBridge } = require('../src/bridge')

test('listing ports reads metadata and bad requests leave the helper usable', async (t) => {
	const bridge = new KvmBridge()
	t.after(() => bridge.close())
	await assert.rejects(bridge.request('set', { command: 'anything;exit', value: '1' }), { code: 'invalid' })
	await assert.rejects(bridge.request('query', { topic: '../some/path' }), { code: 'invalid' })
	await assert.rejects(bridge.request('set', { command: 'route', value: '2', output: 'D' }), { code: 'invalid' })
	const ports = await bridge.request('ports')
	assert.ok(Array.isArray(ports))
	for (const port of ports) {
		assert.equal(typeof port.device, 'string')
		assert.equal(typeof port.description, 'string')
		assert.equal(typeof port.automatic, 'boolean')
	}
})

test('a missing Python executable reports an actionable error and rejects unsafe paths', async (t) => {
	assert.throws(() => new KvmBridge({ python: '\\\\attacker\\share\\python.exe' }), { code: 'invalid' })
	assert.throws(() => new KvmBridge({ python: '/bin/sh' }), { code: 'invalid' })
	const bridge = new KvmBridge({ python: path.join(os.tmpdir(), 'missing-dir', 'python3') })
	t.after(() => bridge.close())
	await assert.rejects(bridge.request('ports'), { code: 'bridge', message: /Python/i })
})

test('default Python bridge works under Companion Node --permission sandbox', {
	skip: process.platform === 'win32', timeout: 10000,
}, async () => {
	const moduleRoot = path.resolve(__dirname, '..')
	const script = [
		`const { KvmBridge } = require(${JSON.stringify(path.join(moduleRoot, 'src', 'bridge.js'))});`,
		'(async () => {',
		'  const bridge = new KvmBridge()',
		'  try {',
		'    const ports = await bridge.request("ports")',
		'    if (!Array.isArray(ports)) throw new Error("expected ports array")',
		'    process.stdout.write("SANDBOX_OK\\n")',
		'  } finally {',
		'    bridge.close()',
		'  }',
		'})().catch((err) => { process.stderr.write(String(err && err.stack || err) + "\\n"); process.exit(1) })',
	].join('\n')
	const child = spawn(process.execPath, [
		'--no-warnings=SecurityWarning',
		'--permission',
		'--allow-fs-read=' + moduleRoot,
		'--allow-child-process',
		'-e', script,
	], { stdio: ['ignore', 'pipe', 'pipe'] })
	let out = ''
	let err = ''
	child.stdout.setEncoding('utf8')
	child.stderr.setEncoding('utf8')
	child.stdout.on('data', (chunk) => { out += chunk })
	child.stderr.on('data', (chunk) => { err += chunk })
	const [code, signal] = await once(child, 'close')
	assert.equal(code, 0, 'Sandboxed bridge failed (code=' + code + ', signal=' + signal + '): ' + err)
	assert.match(out, /SANDBOX_OK/)
})

// Run the real JS process bridge and Python Controller against a kernel PTY.
// The simulated KVM sends no setter acknowledgement and logs every actual write.
const emulator = `
import os, sys
master, slave = os.openpty()
print(os.ttyname(slave), flush=True)
routes = [0, 1, 2]
focus = 1
silent_after_next = False
while True:
    frame = b""
    while len(frame) < 6:
        frame += os.read(master, 6 - len(frame))
    print(frame.hex(), flush=True)
    assert frame[:2] == b"\\xaa\\xbb" and sum(frame[:-1]) & 255 == frame[-1]
    opcode, selector, value = frame[2:5]
    if opcode == 3:
        routes[selector - 1] = value
        continue
    if opcode == 7 and selector == 255:
        silent_after_next = True
        continue
    if opcode == 0x83:
        payload = [1, routes[0], 2, routes[1], 3, routes[2]]
    elif opcode == 0x82:
        if silent_after_next:
            continue
        payload = [focus]
    elif opcode == 0x8C:
        payload = [1]
    else:
        raise AssertionError(frame)
    data = bytes([0xaa, 0xbb, opcode, len(payload), *payload])
    os.write(master, data + bytes([sum(data) & 255]))
`

async function emulatedAdapter(t) {
	const peer = spawn('python3', ['-I', '-S', '-u', '-c', emulator], { stdio: ['ignore', 'pipe', 'inherit'] })
	t.after(() => peer.kill('SIGKILL'))
	const lines = createInterface({ input: peer.stdout })
	t.after(() => lines.close())
	const [port] = await once(lines, 'line')
	const wire = []
	lines.on('line', (frame) => wire.push(frame))
	return { port, wire }
}

test('status, optional queries and verified actions use physical serial framing on a PTY', {
	skip: process.platform === 'win32', timeout: 15000,
}, async (t) => {
	const { port, wire } = await emulatedAdapter(t)
	const bridge = new KvmBridge({ port, timeout: 0.12, deadline: 1, retries: 1 })
	t.after(() => bridge.close())

	assert.deepEqual(await bridge.request('status'), { routing: { A: 1, B: 2, C: 3 }, focus: 2 })
	assert.deepEqual(await bridge.request('query', { topic: 'audio-follow' }), { topic: 'audio-follow', value: 'on' })
	assert.match((await bridge.request('set', { command: 'route', output: 'B', value: '4' })).verified, /Verified route B 4/)
	assert.equal((await bridge.request('status')).routing.B, 4)
	assert.equal(bridge.target.device, port)
	await assert.rejects(bridge.request('set', { command: 'focus', value: 'next' }), { code: 'offline', message: /once/i })
	assert.equal(wire.filter((frame) => frame === 'aabb07ff006b').length, 1)
	assert.equal(wire.filter((frame) => frame === 'aabb0302036d').length, 1)

	// A local USB failure is recoverable without restarting the Python worker.
	assert.equal((await bridge.request('query', { topic: 'audio-follow' })).value, 'on')
})

test('wedged worker is bounded and no write is replayed', {
	skip: process.platform === 'win32', timeout: 12000,
}, async (t) => {
	const temp = await mkdtemp(path.join(os.tmpdir(), 'companion bridge '))
	const executable = path.join(temp, 'python3')
	await writeFile(executable, '#!/bin/sh\nexec sleep 45\n', { mode: 0o755 })
	const bridge = new KvmBridge({ python: executable, deadline: 0.1 })
	t.after(async () => {
		bridge.close()
		await rm(temp, { recursive: true, force: true })
	})
	const hung = bridge.request('set', { command: 'focus', value: 'next' })
	await assert.rejects(bridge.request('status'), { code: 'busy' })
	await assert.rejects(hung, { code: 'bridge', message: /unconfirmed/ })
	assert.equal(bridge.child, null)
	bridge.close()
	await assert.rejects(bridge.request('ports'), { code: 'closed' })
})

test('bundled helper preserves USB identity across worker restart and adapter renumbering', {
	skip: process.platform === 'win32', timeout: 15000,
}, async (t) => {
	const before = await emulatedAdapter(t)
	const after = await emulatedAdapter(t)
	const bundle = await mkdtemp(path.join(os.tmpdir(), 'kvm module '))
	const assets = path.join(bundle, 'python')
	await mkdir(assets)
	const bridgeFile = path.join(bundle, 'main.cjs')
	await copyFile(path.join(__dirname, '../src/bridge.js'), bridgeFile)
	await copyFile(path.join(__dirname, '../python/bridge.py'), path.join(assets, 'bridge.py'))
	const standalone = path.join(assets, 'standalone.py')
	await copyFile(path.join(__dirname, '../../src/kvmcontrol/standalone.py'), standalone)
	// Replace USB enumeration in this staged bundle only. Its OS transport and
	// device verification still exchange actual binary requests with the PTYs.
	await appendFile(standalone, `
def auto_candidates(deadline=None):
    import json
    from pathlib import Path
    records = Path(__file__).with_name("adapters.json").read_text()
    return [PortInfo(**record) for record in json.loads(records)]
`)
	const publishDevice = (device, identity) => writeFile(path.join(assets, 'adapters.json'),
		JSON.stringify([{ device, identity, description: 'Simulated USB adapter' }]))
	await publishDevice(before.port, 'original-ftdi')
	const PackagedBridge = require(bridgeFile).KvmBridge
	const bridge = new PackagedBridge({ deadline: 0.45, timeout: 0.1 })
	t.after(async () => {
		bridge.close()
		await rm(bundle, { recursive: true, force: true })
	})
	await bridge.request('status')
	assert.equal(bridge.target.identity, 'original-ftdi')
	const worker = bridge.child
	const stopped = once(worker, 'close')
	worker.kill('SIGKILL')
	await stopped

	await publishDevice(after.port, 'different-ftdi')
	await assert.rejects(bridge.request('set', { command: 'switch', value: '2' }), { code: 'offline' })
	assert.deepEqual(after.wire, [])
	await publishDevice(after.port, 'original-ftdi')
	assert.equal((await bridge.request('status')).focus, 2)
	assert.equal(bridge.target.device, after.port)
})
