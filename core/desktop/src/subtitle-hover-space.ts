// user:“悬停时按空格”+(透明层不接管键盘；离开横线或会话后必须重新看到松键，
// 因此按住、系统重复或拖着已按下的键进入都不会翻页。)
export function createHoverSpace(sample: () => Promise<boolean | null>, skip: (session: string) => Promise<unknown>) {
  type Watch = { session: string; armed: boolean; timer?: ReturnType<typeof setTimeout> }
  let active: Watch | undefined
  async function tick(watch: Watch) {
    const down = await sample().catch(() => null)
    if (active !== watch) return
    if (down === true && watch.armed) void skip(watch.session).catch(() => undefined)
    watch.armed = down === false
    watch.timer = setTimeout(() => void tick(watch), 28)
  }
  return (session?: string) => {
    if (active?.session === session) return
    clearTimeout(active?.timer)
    active = session ? {session, armed: false} : undefined
    if (active) void tick(active)
  }
}
