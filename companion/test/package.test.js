// SPDX-License-Identifier: MIT
'use strict'

const assert = require('node:assert/strict')
const { fork } = require('node:child_process')
const { once } = require('node:events')
const fs = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const { buffer } = require('node:stream/consumers')
const test = require('node:test')
const { gunzipSync } = require('node:zlib')
const tar = require('tar-stream')
const manifest = require('../companion/manifest.json')

const root = path.resolve(__dirname, '..')
const sources = {
	'companion/manifest.json': 'companion/manifest.json',
	'companion/HELP.md': 'companion/HELP.md',
	'python/bridge.py': 'python/bridge.py',
	'python/standalone.py': '../src/kvmcontrol/standalone.py',
	'LICENSE': '../LICENSE',
}

for (const offline of [false, true]) {
	const type = offline ? 'offline bundle' : 'single module'
	test(type + ' exposes its manifest to the importer and starts from the installed path', async (t) => {
		const suffix = offline ? '-offline-bundle.tar.gz' : '.tgz'
		const archive = path.join(root, 'releases', manifest.id + '-' + manifest.version + suffix)
		const unpack = tar.extract()
		unpack.end(gunzipSync(await fs.readFile(archive)))
		const files = new Map()
		const prefix = offline ? './' + manifest.id + '/' : 'package/'
		let first = true
		for await (const entry of unpack) {
			const { name, type } = entry.header
			if (first) {
				// Both importers infer the root from the first tar entry.
				assert.equal(type, 'directory')
				assert.equal(name, offline ? './' : prefix)
				first = false
			}
			if (type === 'file') {
				assert.ok(name.startsWith(prefix), name)
				files.set(name.slice(prefix.length), await buffer(entry))
			} else {
				assert.equal(type, 'directory')
				entry.resume()
			}
		}
		for (const [name, source] of Object.entries(sources)) {
			const text = files.get(name)?.toString()
			assert.equal(typeof text, 'string', name)
			assert.equal(text.includes('\r'), false, 'CRLF found in packaged ' + name)
			const original = await fs.readFile(path.resolve(root, source), 'utf8')
			assert.equal(text, original.replaceAll('\r\n', '\n'), name)
		}
		assert.match(files.get('THIRD-PARTY-NOTICES.txt').toString(), /Bitfocus AS/)
		assert.equal(files.get('THIRD-PARTY-NOTICES.txt').toString().includes('\r'), false)

		// ProcessManager resolves runtime.entrypoint from the manifest's own
		// directory. Boot the exact bundled file there without any node_modules.
		const installed = await fs.mkdtemp(path.join(os.tmpdir(), 'companion-kvm-'))
		t.after(() => fs.rm(installed, { recursive: true, force: true }))
		const directory = path.join(installed, 'companion')
		await fs.mkdir(directory)
		const manifestPath = path.join(directory, 'manifest.json')
		await fs.writeFile(manifestPath, files.get('companion/manifest.json'))
		const relative = path.posix.join('companion', manifest.runtime.entrypoint)
		assert.ok(files.has(relative), 'Missing entrypoint at ' + relative)
		const entrypoint = path.join(installed, relative)
		await fs.writeFile(entrypoint, files.get(relative))
		const child = fork(entrypoint, [], {
			cwd: installed, execArgv: [], timeout: 7000,
			env: { ...process.env, MODULE_MANIFEST: manifestPath, CONNECTION_ID: 'test', VERIFICATION_TOKEN: 'test' },
			stdio: ['ignore', 'ignore', 'inherit', 'ipc'],
		})
		const closed = once(child, 'close')
		const registered = new Promise((resolve) => {
			child.on('message', (message) => {
				if (message.name === 'register') resolve(message)
			})
		})
		try {
			const message = await Promise.race([
				registered,
				closed.then(([code, signal]) => { throw new Error('Module exited before registration: ' + (code ?? signal)) }),
			])
			assert.deepEqual(JSON.parse(message.payload), {
				apiVersion: manifest.runtime.apiVersion, connectionId: 'test', verificationToken: 'test',
			})
		} finally {
			child.kill()
			await closed
		}
	})
}
