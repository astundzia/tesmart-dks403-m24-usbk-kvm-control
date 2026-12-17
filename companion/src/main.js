// SPDX-License-Identifier: MIT
'use strict'

const { runEntrypoint } = require('@companion-module/base')
const { TesmartKvm } = require('./connection')

runEntrypoint(TesmartKvm, [])
