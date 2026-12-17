// SPDX-License-Identifier: MIT
'use strict'

const pcs = ['1', '2', '3', '4']
const pcsAndNext = [...pcs, 'next']
const outputs = ['A', 'B', 'C']
const onOff = ['off', 'on']

// IDs and values are also the arguments accepted by the Python controller.
const commands = {
	switch: ['Switch all displays and keyboard/mouse', 'PC', pcsAndNext],
	route: ['Route one display', 'PC', pcs],
	focus: ['Switch keyboard/mouse focus', 'PC', pcsAndNext],
	audio: ['Switch audio source', 'PC', pcsAndNext],
	'audio-follow': ['Set audio follow', 'Audio follow', onOff],
	buzzer: ['Set buzzer volume', 'Volume', ['off', 'low', 'medium', 'high']],
	lighting: ['Set lighting mode', 'Mode', ['off', 'basic', 'flowing', 'breathing']],
	compatibility: ['Set keyboard/mouse compatibility mode', 'Mode', onOff],
	network: ['Set network sharing', 'Share network with', ['all', 'off', 'except-1', 'except-2', 'except-3', 'except-4']],
	'mouse-switch': ['Set middle-button switching', 'Middle-button switching', onOff],
	fan: ['Set fan mode', 'Mode', ['off', 'auto', 'low', 'high']],
	scan: ['Set automatic scanning', 'Scanning', onOff],
}

const topics = {
	routing: 'Display routing',
	focus: 'Keyboard/mouse focus',
	audio: 'Audio source',
	'audio-follow': 'Audio follow',
	buzzer: 'Buzzer volume',
	lighting: 'Lighting mode',
	compatibility: 'Keyboard/mouse compatibility mode',
	network: 'Network sharing',
	'mouse-switch': 'Middle-button switching',
	fan: 'Fan mode',
	scan: 'Automatic scanning',
	mixed: 'Mixed-mode status',
	topology: 'Topology byte',
}

function companionId(name) {
	return name.replace(/-/g, '_')
}

function choiceLabel(value) {
	if (pcs.includes(value)) return 'PC ' + value
	if (value === 'next') return 'Next PC'
	if (value === 'all') return 'All PCs'
	if (value.startsWith('except-')) return 'All except PC ' + value.slice(-1)
	return value[0].toUpperCase() + value.slice(1)
}

function dropdown(id, label, values, labelFor = choiceLabel) {
	return {
		type: 'dropdown', id, label, default: values[0],
		choices: values.map((value) => ({ id: value, label: labelFor(value) })),
	}
}

function actions(instance) {
	const definitions = {}
	for (const [command, [name, valueLabel, values]] of Object.entries(commands)) {
		const options = []
		if (command === 'route') options.push(dropdown('output', 'Display', outputs))
		options.push(dropdown('value', valueLabel, values))
		definitions[companionId(command)] = {
			name, options,
			callback: async ({ options: rawOptions } = {}) => {
				const opts = rawOptions && typeof rawOptions === 'object' ? rawOptions : {}
				const value = String(opts.value ?? '').trim()
				if (!values.includes(value)) throw new Error('Invalid ' + command + ' value: ' + value)
				if (command === 'route') {
					const output = String(opts.output ?? '').trim().toUpperCase()
					if (!outputs.includes(output)) throw new Error('Invalid display: ' + output)
					await instance.performCommand(['route', output, value])
				} else {
					await instance.performCommand([command, value])
				}
			},
		}
	}
	definitions.query = {
		name: 'Read a KVM setting',
		options: [dropdown('topic', 'Setting', Object.keys(topics), (topic) => topics[topic])],
		callback: async ({ options: rawOptions } = {}) => {
			const opts = rawOptions && typeof rawOptions === 'object' ? rawOptions : {}
			const topic = String(opts.topic ?? '').trim()
			if (!Object.hasOwn(topics, topic)) throw new Error('Unknown KVM setting: ' + topic)
			await instance.performCommand(['query', topic])
		},
	}
	definitions.status = {
		name: 'Refresh display routing and keyboard/mouse focus',
		options: [],
		callback: async () => { await instance.performCommand(['status']) },
	}
	return definitions
}

function readRoutes(state) {
	// The controller formats a validated routing reply as "A=PC1 B=PC2 C=PC3".
	const match = /^A=(PC[1-4]) B=(PC[1-4]) C=(PC[1-4])$/.exec(state?.routing ?? '')
	return match ? { A: match[1], B: match[2], C: match[3] } : {}
}

const activeStyle = { color: 0xffffff, bgcolor: 0x11623e }

function feedbacks(instance) {
	const booleanFeedback = (name, options, evaluate) => ({
		type: 'boolean', name, options, defaultStyle: activeStyle,
		callback: ({ options: rawOptions } = {}) => {
			const opts = rawOptions && typeof rawOptions === 'object' ? rawOptions : {}
			return Boolean(instance.kvmOnline && evaluate(opts))
		},
	})
	const pc = dropdown('value', 'PC', pcs)
	const output = dropdown('output', 'Display', outputs)
	return {
		online: booleanFeedback('KVM is online', [], () => true),
		focused_pc: booleanFeedback('Keyboard/mouse focus is on PC', [pc],
			({ value }) => instance.currentState?.focus === 'PC' + String(value ?? '').trim()),
		routed_to_pc: booleanFeedback('Display is routed to PC', [output, pc],
			({ output, value }) => readRoutes(instance.currentState)[String(output ?? '').trim().toUpperCase()] === 'PC' + String(value ?? '').trim()),
		all_on_pc: booleanFeedback('All displays and keyboard/mouse are on PC', [pc], ({ value }) => {
			const state = instance.currentState
			const routes = readRoutes(state)
			const pcLabel = 'PC' + String(value ?? '').trim()
			return state?.focus === pcLabel && outputs.every((output) => routes[output] === pcLabel)
		}),
	}
}

function variableDefinitions() {
	return [
		{ variableId: 'connection', name: 'KVM connection' },
		...outputs.map((output) => ({ variableId: 'output_' + output.toLowerCase(), name: 'PC on display ' + output })),
		...Object.entries(topics).map(([topic, name]) => ({ variableId: companionId(topic), name })),
	]
}

function presets() {
	const definitions = {}
	function button(category, name, text, actionId, feedbackId, options) {
		return {
			type: 'button', category, name,
			style: { text, size: 'auto', color: 0xffffff, bgcolor: 0x20242b },
			steps: [{ down: [{ actionId, options }], up: [] }],
			feedbacks: [{ feedbackId, options, style: activeStyle }],
		}
	}
	for (const value of pcs) {
		const pc = 'PC ' + value
		definitions['switch_' + value] = button('Switch all displays', 'Switch everything to ' + pc,
			'All\n' + pc, 'switch', 'all_on_pc', { value })
		definitions['focus_' + value] = button('Keyboard and mouse focus', 'Focus keyboard/mouse on ' + pc,
			'KM\n' + pc, 'focus', 'focused_pc', { value })
		for (const output of outputs) {
			definitions['route_' + output.toLowerCase() + '_' + value] = button('Display ' + output,
				'Route display ' + output + ' to ' + pc, output + '\n' + pc, 'route', 'routed_to_pc', { output, value })
		}
	}
	return definitions
}

function updateControls(instance) {
	const state = instance.kvmOnline ? instance.currentState : undefined
	const values = { connection: instance.kvmOnline ? 'Online' : 'Offline' }
	const routes = readRoutes(state)
	for (const output of outputs) values['output_' + output.toLowerCase()] = routes[output] ?? ''
	for (const topic of Object.keys(topics)) values[companionId(topic)] = state?.[topic] ?? ''
	instance.setVariableValues(values)
	instance.checkFeedbacks()
}

function installControls(instance) {
	instance.setActionDefinitions(actions(instance))
	instance.setFeedbackDefinitions(feedbacks(instance))
	instance.setVariableDefinitions(variableDefinitions())
	instance.setPresetDefinitions(presets())
	updateControls(instance)
}

module.exports = { installControls, updateControls }
