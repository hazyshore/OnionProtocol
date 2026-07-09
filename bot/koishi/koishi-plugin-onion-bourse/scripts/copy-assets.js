'use strict'

const fs = require('node:fs')
const path = require('node:path')

const root = path.resolve(__dirname, '..')
const templateSource = path.join(root, 'src', 'templates')
const templateTarget = path.join(root, 'lib', 'templates')

fs.rmSync(templateTarget, { recursive: true, force: true })
fs.cpSync(templateSource, templateTarget, { recursive: true })
