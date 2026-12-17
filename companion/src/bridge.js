// SPDX-License-Identifier: MIT
'use strict'

const { execFile, spawn } = require('node:child_process')
const { existsSync } = require('node:fs')
const path = require('node:path')
const { promisify } = require('node:util')

const execFileAsync = promisify(execFile)
const methods = new Set(['ports', 'status', 'query', 'set'])
const maxLineLength = 256 * 1024
const maxConfigLength = 4096
const allowedPythonName = /^(?:python(?:3(?:\.\d+)?)?|py)(?:\.exe)?$/i

function failure(code, message) {
	return Object.assign(new Error(message || 'Unknown KVM bridge error'), { code })
}

function validatePythonPath(raw) {
	if (typeof raw !== 'string' || raw.includes('\0') || raw.length > maxConfigLength) {
		throw failure('invalid', 'Invalid Python executable')
	}
	const trimmed = raw.trim().replace(/^"(.*)"$/, '$1')
	if (!trimmed) return ''
	if (/^(?:\\\\|\/\/)/.test(trimmed)) {
		throw failure('invalid', 'Network/UNC paths are not allowed for Python executable')
	}
	const segments = trimmed.split(/[\\/]+/)
	if (segments.includes('..')) {
		throw failure('invalid', 'Relative parent segments are not allowed in Python executable')
	}
	const base = path.basename(trimmed)
	if (!allowedPythonName.test(base)) {
		throw failure('invalid', 'Python executable must name python, python3, or py')
	}
	return trimmed
}

function isValidTarget(target) {
	if (!target || typeof target !== 'object' || Array.isArray(target)) return false
	const keys = Object.keys(target)
	if (keys.some((k) => !['device', 'description', 'identity'].includes(k))) return false
	if (typeof target.device !== 'string' || !target.device || target.device.length > maxConfigLength) return false
	if (target.description !== undefined && typeof target.description !== 'string') return false
	if (target.identity !== undefined && target.identity !== null && typeof target.identity !== 'string') return false
	return true
}

function helperScript() {
	for (const base of [__dirname, path.dirname(__dirname)]) {
		const candidate = path.join(base, 'python', 'bridge.py')
		try {
			if (existsSync(candidate)) return candidate
		} catch (err) {
			if (err && err.code === 'ERR_ACCESS_DENIED') continue
			throw err
		}
	}
	throw failure('bridge', 'Missing packaged Python helper (python/bridge.py)')
}

async function resolvePosixPython(signal) {
	// Companion 5.1.3 runs Node 22 modules under --permission with --allow-fs-read
	// scoped to the module directory, so never stat system paths with existsSync.
	for (const candidate of ['python3', '/opt/homebrew/bin/python3', '/usr/local/bin/python3', '/usr/bin/python3']) {
		try {
			await execFileAsync(candidate, ['-I', '-S', '-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 9) else 1)'], {
				timeout: 2000, maxBuffer: 1024, signal,
			})
			return candidate
		} catch (err) {
			if (signal.aborted) throw failure('closed', 'KVM bridge closed')
		}
	}
	return 'python3'
}

async function interpreter(custom, signal) {
	if (process.platform !== 'win32') return custom || resolvePosixPython(signal)
	if (custom && !/^py(?:\.exe)?$/i.test(path.basename(custom))) return custom

	// Launch the interpreter itself so closing the connection kills the worker,
	// not just a Windows py.exe wrapper. No KVM command runs during this lookup.
	try {
		const { stdout } = await execFileAsync(custom || 'py', ['-3', '-I', '-S', '-X', 'utf8', '-c', 'import sys; print(sys.executable)'], {
			windowsHide: true, timeout: 3000, maxBuffer: 8192, signal,
		})
		const executable = stdout.trim()
		if (!executable || executable.includes('\n') || executable.includes('\r') || !path.isAbsolute(executable)) {
			throw new Error('Invalid Python executable path')
		}
		return executable
	} catch (err) {
		if (signal.aborted) throw failure('closed', 'KVM bridge closed')
		if (custom) throw failure('bridge', 'Cannot start Python 3.9+ helper: ' + (err.message || err.code || 'failed'))
		return 'python.exe'
	}
}

class KvmBridge {
	constructor({ port = 'auto', python = '', timeout = 0.5, deadline = 8, retries = 2 } = {}) {
		if (typeof port !== 'string' || !port.trim() || port.includes('\0') || port.length > maxConfigLength) {
			throw failure('invalid', 'Invalid serial port')
		}
		const validatedPython = validatePythonPath(python)
		if (![timeout, deadline].every((x) => Number.isFinite(x) && x > 0 && x <= 86400))
			throw failure('invalid', 'Timeout and deadline must be positive seconds (maximum 86400)')
		if (!Number.isInteger(retries) || retries < 0 || retries > 100) throw failure('invalid', 'Invalid retry count')
		this.config = { port: port.trim(), timeout, deadline, retries }
		this.python = validatedPython
		this.target = null
		this.sequence = 0
		this.abort = new AbortController()
		this.busy = false
		this.child = null
		this.starting = null
		this.pending = null
	}

	async start() {
		if (this.child) return
		if (this.starting) return this.starting
		this.starting = (async () => {
			const executable = await interpreter(this.python, this.abort.signal)
			if (this.abort.signal.aborted) throw failure('closed', 'KVM bridge closed')
			const config = JSON.stringify({ ...this.config, target: this.target })
			const child = spawn(executable, ['-I', '-S', '-B', '-u', '-X', 'utf8', helperScript(), config], {
				shell: false, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
			})
			this.child = child
			let buffer = ''
			let diagnostic = ''
			child.stderr.setEncoding('utf8')
			child.stderr.on('data', (data) => { diagnostic = (diagnostic + data).slice(-4096) })
			child.stdout.setEncoding('utf8')
			child.stdout.on('data', (data) => {
				if (child !== this.child) return
				buffer += data
				let end
				while ((end = buffer.indexOf('\n')) !== -1) {
					if (end > maxLineLength) break
					const line = buffer.slice(0, end)
					buffer = buffer.slice(end + 1)
					try {
						this.onMessage(JSON.parse(line))
					} catch (err) {
						this.disconnect(child, failure('bridge', 'Invalid Python bridge response: ' + err.message))
						return
					}
				}
				if (buffer.length > maxLineLength) this.disconnect(child, failure('bridge', 'Python bridge response exceeded size limit'))
			})
			child.stdin.on('error', (err) => {
				if (err.code === 'EPIPE') return  // Let the imminent 'close' event deliver stderr diagnostics.
				this.disconnect(child, failure('bridge', 'Python input pipe: ' + err.message))
			})
			child.on('error', (err) => this.disconnect(child, failure('bridge', 'Cannot start Python 3.9+ helper: ' + err.message)))
			child.once('close', (code, signal) => {
				const reason = diagnostic.trim() || signal || 'exit ' + code
				this.disconnect(child, failure('bridge', 'Python helper stopped: ' + reason))
			})
		})()
		try {
			await this.starting
		} finally {
			this.starting = null
		}
	}

	onMessage(message) {
		if (!message || typeof message !== 'object' || Array.isArray(message)) {
			throw new Error('response must be a JSON object')
		}
		if (Object.hasOwn(message, 'target')) {
			if (!this.pending || !isValidTarget(message.target)) throw new Error('invalid target update')
			this.target = message.target
			return
		}
		const pending = this.pending
		if (!pending || message.id !== pending.id) throw new Error('unexpected request ID')
		clearTimeout(pending.timer)
		this.pending = null
		if (Object.hasOwn(message, 'error')) {
			pending.reject(failure(message.code || 'bridge', message.error || 'Unknown Python bridge error'))
		} else if (Object.hasOwn(message, 'result')) {
			pending.resolve(message.result)
		} else {
			pending.reject(failure('bridge', 'Python bridge reply omitted both result and error'))
		}
	}

	disconnect(child, error) {
		if (!child || child !== this.child) return
		this.child = null
		child.stdin.destroy()
		child.stdout.destroy()
		child.stderr.destroy()
		child.kill('SIGKILL')
		if (this.pending) {
			const { timer, reject, method } = this.pending
			clearTimeout(timer)
			this.pending = null
			if (method === 'set') error.message += '. Delivery is unconfirmed; check the KVM before repeating.'
			reject(error)
		}
	}

	async request(method, args = {}) {
		if (this.abort.signal.aborted) throw failure('closed', 'KVM bridge closed')
		if (this.busy) throw failure('busy', 'KVM bridge already processing a request')
		if (!methods.has(method) || !args || typeof args !== 'object' || Array.isArray(args))
			throw failure('invalid', 'Invalid KVM bridge request')

		const id = ++this.sequence
		const line = JSON.stringify({ id, method, args }) + '\n'
		if (line.length > 8192) throw failure('invalid', 'KVM bridge request exceeded size limit')
		this.busy = true
		try {
			await this.start()
			if (this.abort.signal.aborted) throw failure('closed', 'KVM bridge closed')
			const child = this.child
			if (!child) throw failure('bridge', 'Python helper is unavailable')
			return await new Promise((resolve, reject) => {
				// Give the bounded Python command time to report its own useful error.
				// A wedged native driver or interpreter is terminated here; never replay.
				const budgetSeconds = typeof args.deadline === 'number' && Number.isFinite(args.deadline) && args.deadline > 0
					? Math.min(args.deadline, this.config.deadline) : this.config.deadline
				const timer = setTimeout(() => this.disconnect(child, failure('bridge', 'Python helper did not respond before its deadline')),
					budgetSeconds * 1000 + 3000)
				this.pending = { id, method, timer, resolve, reject }
				child.stdin.write(line, (err) => {
					if (err && err.code !== 'EPIPE') {
						this.disconnect(child, failure('bridge', 'Python helper write failed: ' + err.message))
					}
				})
			})
		} finally {
			this.busy = false
		}
	}

	close() {
		this.abort.abort()
		this.disconnect(this.child, failure('closed', 'KVM bridge closed'))
	}
}

module.exports = { KvmBridge }
