'use strict'

function normalizeArg(value) {
  return String(value || '').trim()
}

function formatHelpText() {
  return [
    'OnionProtocol 指令：',
    'op ping  检查机器人在线状态',
    'op help  查看本帮助',
    'op guid <GUID>  查询本地仓库 Mod 收录状态',
    'op shader <名称>  查询本地仓库 Shader 收录状态',
    'op ocr [文字/图片]  识别缺失 Mod 截图并查询本地仓库',
    'op coin  查询当前洋葱币',
    'op bank  查看钱包和银行余额',
    'op bank in 100  存入银行',
    'op bank out 100  从银行取出',
    'op pay @用户 100  转账给其他用户',
    'op sign  每日签到领取洋葱币，已绑定麻瓜屋时顺便网站签到',
    'op loan [金额]  查看或申请借款',
    'op repay <金额>  偿还借款',
    'op lottery [次数]  消耗洋葱币抽奖',
    'op 抽奖概率  查看当前奖项概率和保底概率',
    'op shop  查看积分商店',
    'op shop buy <商品ID>  购买商店道具',
    'op bag  查看背包道具',
    'op bag detail <道具ID>  查看道具详情',
    'op use <道具ID>  使用背包道具',
    'op rank [类型]  查看排行榜',
    'op name 昵称  设置排行榜显示名',
    'op mguawu  查看麻瓜屋绑定状态',
    'op mguawu bind <绑定码>  绑定麻瓜屋账号',
    'op mguawu sign  执行麻瓜屋网站签到',
    'op mguawu exchange 1000  用洋葱币兑换网站积分',
    'op diag <GUID>  诊断本地仓库查询链路',
    'op filetest [扩展名] [MB]  发送测试文件，可加 space/realzip',
    'op send <序号>  发送已确认的补齐结果',
  ].join('\n')
}

async function routeOpCommand(ctx, config, argv, input, state, handlers) {
  const text = normalizeArg(input)
  if (!text || text === 'help' || text === '-h' || text === '--help') {
    return formatHelpText()
  }

  if (/^ocr(?:\s|$|<)/i.test(text)) {
    const arg = text.replace(/^ocr/i, '').trim()
    return handlers.handleOcr(ctx, config, argv, arg, state.recentImages, state.pendingDownloads)
  }

  const [name, ...rest] = text.split(/\s+/)
  const arg = rest.join(' ').trim()
  const mguawuReply = await handlers.routeMguawuCommand(ctx, config, argv, name, arg)
  if (mguawuReply) return mguawuReply

  const economyReply = await handlers.routeEconomyCommand(ctx, config, argv, name, arg)
  if (economyReply) return economyReply

  if (name === 'ping') return 'OnionProtocol 机器人在线'
  if (name === 'guid') return handlers.handleGuid(ctx, config, argv, arg, state.pendingDownloads)
  if (name === 'shader') return handlers.handleShader(ctx, config, argv, arg, state.pendingDownloads)
  if (name === 'ocr') return handlers.handleOcr(ctx, config, argv, arg, state.recentImages, state.pendingDownloads)
  if (name === 'diag' || name === 'debug') return handlers.handleDiag(config, argv.session, arg)
  if (name === 'filetest') {
    if ((argv.session && argv.session.user && argv.session.user.authority || 0) < config.adminAuthority) {
      return '权限不足。'
    }
    return handlers.handleFileTest(config, argv.session, arg)
  }
  if (name === 'send') {
    if ((argv.session && argv.session.user && argv.session.user.authority || 0) < config.adminAuthority) {
      return '权限不足。'
    }
    if (!arg) return '用法：op send <编号>'
    if (!config.allowGroupFileSend) {
      return [
        '文件发送当前未开启。',
        '请先验证 QQ 官方适配器的文件发送能力，再启用 allowGroupFileSend。',
      ].join('\n')
    }
    return `已收到发送请求：${arg}。但文件发送功能尚未实现。`
  }

  return `未知 OnionProtocol 命令：${name}\n发送 "op help" 查看可用命令。`
}

module.exports = {
  formatHelpText,
  routeOpCommand,
}
