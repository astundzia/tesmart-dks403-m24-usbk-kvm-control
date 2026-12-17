// SPDX-License-Identifier: MIT
'use strict'

const { InstanceBase, InstanceStatus } = require('@companion-module/base')
const { KvmBridge } = require('./bridge')
const { installControls, updateControls } = require('./controls')

const pollInterval = 2000
const maxOfflineInterval = 15000
const portScanInterval = 10000
const maxQueuedActions = 8

class TesmartKvm extends InstanceBase {
	async init(config) {
		this.ports = []
		this.currentState = {}
		this.kvmOnline = false
		installControls(this)
		await this.configUpdated(config)
	}

	getConfigFields() {
		// Companion also asks for these defaults before the first init().
		const choices = [{ id: 'auto', label: 'Automatically find the TESmart KVM' }]
		for (const port of this.ports || []) {
			const label = port.description && port.description !== 'n/a'
				? port.device + ' — ' + port.description : port.device
			choices.push({ id: port.device, label })
		}
		const saved = this.session?.port
		if (saved && !choices.some((choice) => choice.id === saved)) {
			choices.push({ id: saved, label: saved + ' (saved port)' })
		}
		return [
			{ type: 'dropdown', id: 'port', label: 'USB serial port on the Companion computer', width: 12,
				default: 'auto', choices, allowCustom: true, minChoicesForSearch: 0,
				tooltip: 'Select a detected port or enter a COM number or /dev path. Reopen settings after plugging in an adapter.' },
			{ type: 'textinput', id: 'python', label: 'Python executable (optional)', width: 12, default: '',
				tooltip: 'Leave blank for automatic Python 3 discovery, or enter the full path to Python 3.9+ without arguments.' },
		]
	}

	async configUpdated(config) {
		const port = String(config?.port || 'auto').trim() || 'auto'
		const python = String(config?.python || '').trim()
		if (this.session?.port === port && this.session.python === python) return
		this.stopSession()
		this.ports = []
		this.kvmOnline = false
		this.currentState = {}
		updateControls(this)
		let bridge
		try {
			bridge = new KvmBridge({ port, python })
		} catch (error) {
			this.log('warn', error.message)
			this.updateStatus(InstanceStatus.BadConfig, error.message)
			return
		}
		this.updateStatus(InstanceStatus.Connecting)
		const session = {
			port, python, bridge, queue: Promise.resolve(),
			pending: 0, disconnections: 0, nextScan: 0, lastError: '',
			offlineFailures: 0, timer: null,
		}
		this.session = session
		// Return control to Companion while the USB adapter is being located.
		void this.poll(session)
	}

	async destroy() {
		this.stopSession()
	}

	stopSession() {
		const session = this.session
		this.session = null
		if (session) {
			clearTimeout(session.timer)
			session.timer = null
			session.bridge.close()
		}
	}

	// The poller and button presses share one port and one controller identity.
	// An operation for an old configuration must never run on a replacement KVM.
	enqueue(session, operation, { optionalTopic = false } = {}) {
		session.queue = session.queue.then(async () => {
			if (session !== this.session) return
			try {
				await operation()
			} catch (error) {
				if (session !== this.session) return
				if (error.code === 'invalid') {
					if (session.lastError !== error.message) this.log('warn', error.message)
					session.lastError = error.message
					if (!optionalTopic && !this.kvmOnline) {
						this.updateStatus(InstanceStatus.BadConfig, error.message)
					}
					return
				}
				if (optionalTopic && this.kvmOnline && error.code === 'offline') {
					// A single unsupported/silent optional query should not knock a live
					// KVM connection offline or blank working display feedbacks.
					this.log('warn', error.message)
					return
				}
				if (this.kvmOnline || session.lastError !== error.message) this.log('warn', error.message)
				session.lastError = error.message
				if (this.kvmOnline) session.disconnections++
				session.offlineFailures++
				this.kvmOnline = false
				this.currentState = {}
				updateControls(this)
				const status = error.code === 'ambiguous' ? InstanceStatus.BadConfig : InstanceStatus.ConnectionFailure
				this.updateStatus(status, error.message)
			}
		})
		return session.queue
	}

	nextPollDelay(session) {
		if (this.kvmOnline || session.offlineFailures <= 0) return pollInterval
		const shift = Math.min(session.offlineFailures - 1, 3)
		return Math.min(pollInterval * (1 << shift), maxOfflineInterval)
	}

	async poll(session) {
		await this.enqueue(session, async () => {
			// Scan serial ports on startup and while offline/reconnecting so online
			// polling stays lightweight and never stalls button presses.
			if (!this.kvmOnline && performance.now() >= session.nextScan) {
				session.nextScan = performance.now() + portScanInterval
				try {
					const ports = await session.bridge.request('ports')
					if (this.session !== session) return
					this.ports = ports
				} catch (error) {
					if (this.session !== session) return
					if (error.code === 'bridge') throw error
					// A pinned port can still work if the OS cannot list devices.
					this.log('debug', 'Serial port list unavailable: ' + error.message)
				}
			}
			const pollArgs = this.kvmOnline ? {} : { deadline: 2.0, retries: 0 }
			await this.readStatus(session, pollArgs)
		})
		if (this.session === session) {
			session.timer = setTimeout(() => void this.poll(session), this.nextPollDelay(session))
		}
	}

	async readStatus(session, args = {}) {
		const { routing, focus } = await session.bridge.request('status', args)
		if (this.session !== session) return
		this.currentState.routing = ['A', 'B', 'C'].map((output) => output + '=PC' + routing[output]).join(' ')
		this.currentState.focus = 'PC' + focus
		this.kvmOnline = true
		session.lastError = ''
		session.offlineFailures = 0
		this.updateStatus(InstanceStatus.Ok, session.bridge.target?.device || session.port)
		updateControls(this)
	}

	async readTopic(session, topic) {
		const result = await session.bridge.request('query', { topic })
		if (this.session !== session) return
		this.currentState[topic] = result.value
		if (!this.kvmOnline) {
			await this.readStatus(session)
			return
		}
		updateControls(this)
	}

	async performCommand(argv) {
		const session = this.session
		if (!session) return
		const [command] = argv
		const write = command !== 'status' && command !== 'query'
		if (write && !this.kvmOnline) {
			this.log('warn', 'KVM is offline. Button press discarded.')
			return
		}
		if (session.pending >= maxQueuedActions) {
			this.log('warn', 'KVM is busy. Button press discarded.')
			return
		}
		const expires = performance.now() + 8000
		const disconnectionsAtPress = session.disconnections
		session.pending++
		try {
			await this.enqueue(session, async () => {
				// A status refresh ahead of this button can already have restored the connection.
				if (performance.now() >= expires || (write && session.disconnections !== disconnectionsAtPress)) {
					this.log('warn', 'Button press expired or the KVM disconnected before it could run.')
					return
				}
				if (command === 'status') return this.readStatus(session)
				if (command === 'query') return this.readTopic(session, argv[1])
				const args = command === 'route' ? { command, output: argv[1], value: argv[2] } : { command, value: argv[1] }
				const result = await session.bridge.request('set', args)
				if (this.session !== session) return
				this.log('info', result.verified)
				// A setter has already been verified. Only read after this point.
				if (['route', 'switch', 'focus'].includes(command)) return this.readStatus(session)
				await this.readTopic(session, command)
			}, { optionalTopic: command === 'query' })
		} finally {
			session.pending--
		}
	}
}

module.exports = { TesmartKvm }
