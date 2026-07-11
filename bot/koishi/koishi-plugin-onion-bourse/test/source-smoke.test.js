'use strict'

const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const root = path.resolve(__dirname, '..')

test('package metadata is the OnionProtocol source-restored fork', () => {
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8'))
  assert.equal(manifest.name, 'koishi-plugin-onion-bourse')
  assert.equal(manifest.license, 'GPL-3.0')
  assert.equal(manifest.main, 'lib/index.js')
  assert.equal(manifest.typings, 'lib/index.d.ts')
})

test('built plugin exports expected public interface', () => {
  const plugin = require(path.join(root, 'lib', 'index.js'))
  assert.equal(plugin.name, 'onion-bourse')
  assert.equal(typeof plugin.apply, 'function')
  assert.ok(plugin.Config)
  assert.deepEqual(plugin.inject, {
    required: ['database', 'puppeteer'],
    optional: ['monetary'],
  })
})

test('templates and bundled assets are present', () => {
  assert.ok(fs.existsSync(path.join(root, 'lib', 'templates', 'stock-chart.html')))
  assert.ok(fs.existsSync(path.join(root, 'lib', 'templates', 'holding-card.html')))
  assert.ok(fs.existsSync(path.join(root, 'lib', 'templates', 'trade-result.html')))
  assert.ok(fs.existsSync(path.join(root, 'assets', 'fonts', 'RobotoMono-Regular.ttf')))
  assert.ok(fs.existsSync(path.join(root, 'assets', 'icons', 'stock.svg')))
})

test('core config keys are retained', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  for (const key of ['currency', 'stockName', 'initialPrice', 'precisionInteger', 'sellFeeTiers', 'tradingDayMode', 'manualControlMaxMovePercent', 'manualControlSettleToTarget', 'enableProfitTracking', 'profitRankLimit', 'baseVolume', 'enableTradeImpact', 'tradeImpactStrength']) {
    assert.match(text, new RegExp(`${key}:`))
  }
})

test('bourse expansion profit tracking is integrated', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  assert.match(text, /user_trade_history/)
  assert.match(text, /dividend_log/)
  assert.match(text, /bourse\/sell-settled/)
  assert.match(text, /stock\.profitrank/)
  assert.match(text, /stock\.收益排行/)
})

test('market enrichment features are present', () => {
  const text = fs.readFileSync(path.join(root, 'src', 'index.ts'), 'utf8')
  const template = fs.readFileSync(path.join(root, 'src', 'templates', 'stock-chart.html'), 'utf8')
  assert.match(text, /volume: "double"/)
  assert.match(text, /applyTradeImpact/)
  assert.match(text, /tradeImpactReturn/)
  assert.match(text, /bullish_shakeout_rally/)
  assert.match(text, /bearish_false_breakout/)
  assert.match(text, /neutral_pinbar_down/)
  assert.match(template, /const volumes =/)
  assert.match(template, /renderKLineChart/)
})
