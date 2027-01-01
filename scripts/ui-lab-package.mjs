// Assemble the private, backend-free preview. The coverage index is a source inventory,
// not a claim that every control has been exercised on every physical device.
import {readFile,writeFile,cp,readdir} from 'node:fs/promises';
import {resolve,dirname,relative} from 'node:path';import {fileURLToPath} from 'node:url';
const root=resolve(dirname(fileURLToPath(import.meta.url)),'..'), ui=resolve(root,'core/ui'), out=resolve(ui,'dist-ui-lab');
const escape=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const flows=[
 ['定时任务 · 自动化','真实任务列表、筛选、新建、五种调度方式、模型和会话绑定、暂停、恢复、取消、历史与失败重试；不执行真实任务','arrange-lab.html'],
 ['设置 · 交互体验','真实 CoreSettings 界面：桌面及手机导航、通用、权限、上下文、工具模式、模拟调用、更新；模型、语音和配对的专项体验另见对应入口','settings-lab.html'],
 ['语音设置与音色工坊','真实 STT/TTS 设置、下载取消与失败、WAV 导出、音色训练界面；仅合成数据，不访问真实设备','voice-lab.html'],
 ['首次使用 · 模型与偏好','真实首次使用界面：语言、跳过、已有模型、模拟连接及偏好失败重试；示例密钥，不访问真实服务','onboarding-lab.html'],
 ['设备配对 · 本机与其他设备','真实设备卡和配对页，模拟出码、重新生成、输入校验、错误重试和对方确认；不访问实际设备','pairing-lab.html'],
 ['本地模型 · 获取和部署','模拟搜索、导入、下载、配置、启动/停止、验证工具及添加目录；真实桌面组件，不运行模型','local-model-lab.html'],
 ['会话 · 本地模型启动','真实模型选择器：就地启动、切换、失败反馈及配置跳转；保留草稿；模拟运行','local-model-lab.html?scenario=composer'],
 ['库 · 文件与资产','真实桌面/手机库界面：索引、收藏、评分、集合、文件操作、离线资产重关联；无实盘访问','?mode=library'],
 ['模型与供应商 · 完整目录','搜索、筛选、供应商添加、模型添加及编辑、启停、分组、兜底、错误恢复；真实组件／隔离数据','model-lab.html'],
 ['Easy Net · 完整工作区','首页提交下载 → 下载列表管理、失败重试、代理订阅与开关、加速与设置；使用真实页面，后端隔离模拟','?mode=network'],
 ['完整体验 · 上传到交付','填写并发送附件 → 流式回复 → 提问 → 审批 → 委派 → 可独立聊天/查看N → 完成与成果保存','?scenario=journey'],
 ['Ping · 实时回答','等待、流出、复制、停止、关窗和模型异常','?scenario=ping-stream'],
 ['Ping · 截图标注','导入示例图、真实框选、标注、导出与取消','?mode=capture'],
 ['实时模式 · 控制条','启动、启动失败、活跃、静音、播报控制和结束；不访问实机屏幕/麦克风','?mode=realtime'],
 ['个人助理 · 开始','打开、空闲、输入、发送、流式输出、停止、恢复输入','?scenario=stream'],
 ['个人助理 · 任务','委派、轮播当前任务、点击状态卡、任务清单、进入项目',''],
 ['普通会话','项目、历史、工作过程、展开/折叠、工具调用、错误及结果','?scenario=process'],
 ['附件 · 发送','添加来源、选择文件、图片/文档缩略图、预览、移除、发送','?scenario=attachments'],
 ['附件 · 上传失败','失败原因、重试、移除、继续发送','?scenario=attachment-error'],
 ['附件 · 成果','成果文件、图片、预览灯箱、保存动作、返回、失败反馈','?scenario=deliverable'],
 ['问题 · 多选与输入','问题出现、选择、填写、提交、收起/展开、跳过','?scenario=question'],
 ['审批 · Sunday','卡片出现、确认、拒绝、关闭、恢复聊天','?scenario=approval'],
 ['审批 · 项目','输入区接管、确认、拒绝、恢复输入区','?mode=project&scenario=approval'],
 ['项目 · 目标与待发送','目标、队列、折叠、编辑、删除、排序、即时引导','?scenario=queue'],
 ['发送失败','状态胶囊、诊断、重试、重新编辑','?scenario=send-error'],
 ['断开与恢复','离线状态、审批禁用、恢复后继续','?scenario=offline'],
 ['确认与重命名','通用危险确认、取消、键盘避让、输入','?scenario=dialog'],
 ['自动浮窗','出现、主栏避让、叠加、拖动、切换、关闭、恢复','?scenario=float'],
 ['快速工具 · Ping','进入、答案、关闭，独立卡片','?mode=ping'],
 ['长输入与键盘','单行到多行、滚动、清空后回胶囊；真实编辑器','?editor=production'],
 ['暗色主题','主题、聊天、附件、菜单及浮层','?theme=dark'],
];
// Optional, prebuilt Android production renderer with a synthetic-only native bridge.
const mobileDist=process.env.SUNDAY_MOBILE_LAB_DIST;
if(mobileDist){
 const app=resolve(out,'mobile-app');
 await cp(resolve(mobileDist),app,{recursive:true});
 const entry=resolve(app,'index-android.html'), page=await readFile(entry,'utf8');
 if(!page.includes('<script type="module"'))throw new Error('Android renderer entry not found');
 await writeFile(entry,page.replace('<script type="module"','<script src="./preview-fixture.js"></script>\n<script type="module"'),'utf8');
 await cp(resolve(root,'scripts/ui-lab-mobile-fixture.js'),resolve(app,'preview-fixture.js'));
 await cp(resolve(root,'scripts/ui-lab-mobile.html'),resolve(out,'mobile-lab.html'));
 flows.unshift(['手机版 · 完整导航与对话','真实 Android 渲染入口，模拟数据：底栏切换、更多、重置确认、归档回看','mobile-lab.html']);
}
const gallery=[['新手引导与首次配置','FirstRun'],['会话列表和项目管理','CoreProject'],['完整输入控件','Composer'],['历史、消息与 Markdown','MessageView'],['审批、发送状态与执行控制','CorePendingDecisionPanel'],['文件与多媒体预览','Preview'],['库、材料、笔记与图谱','Materials'],['模型下载、部署、配置','DesktopLocalModels'],['模型目录','CoreModelCatalog'],['设置、账户、主题','CoreSettings'],['插件市场、配置','Plugin'],['Easy Net 网络与下载','Network'],['远程设备、配对、桌面','Remote'],['STT / TTS 与实时交互','Voice'],['工作流、任务和计划','Workflow'],['自动化','CoreArrangeManager'],['截图、标注','CaptureEditor'],['工具、技能、钩子','CoreSkillsEditor'],['所有公共控件与过渡','SundayMotion']];
const native=[['实机/OS','安装/升级、系统窗口、通知、系统文件选择/保存、IME、摄像头、麦克风、后台服务'],['真实后端','API 配置、模型推理、音视频与 STT/TTS、实际下载、远端配对与数据同步、权限执行、跨用户建联'],['动画完整性','JS/原生运行时分支、动态测量、设备掉帧与触觉反馈必须在对应产品路径逐项实测。']];
const paths=[];async function walk(dir){for(const e of await readdir(dir,{withFileTypes:true})){if(['node_modules','dist','archived','design-system','ui-lab','demo'].includes(e.name))continue;const p=resolve(dir,e.name);if(e.isDirectory())await walk(p);else if(/\.(vue|css|ts|tsx|js|html)$/.test(e.name)&&!e.name.endsWith('.d.ts'))paths.push(p)}}
await walk(resolve(ui,'src'));await walk(resolve(root,'core/desktop/src'));const plugins=resolve(root,'core/src/lamtools_core/plugins/bundled');for(const e of await readdir(plugins,{withFileTypes:true})){if(e.isDirectory())try{await walk(resolve(plugins,e.name,'ui'))}catch(err){if(err.code!=='ENOENT')throw err}}
const motions=[],components=[];for(const path of paths.sort()){const source=await readFile(path,'utf8'),rel=relative(root,path).replaceAll('\\','/');if(path.endsWith('.vue'))components.push({path:rel,events:[...new Set([...source.matchAll(/@([\w:-]+)(?:\.[\w-]+)*\s*=/g)].map(m=>m[1]))].sort()});const keyframes=[...new Set([...source.matchAll(/@(?:-webkit-)?keyframes\s+([\w-]+)/g)].map(m=>m[1]))];const vue=[...new Set([...source.matchAll(/<Transition(?:Group)?\b[^>]*?\bname=["']([^"']+)["']/gs)].map(m=>m[1]))];const css=[...new Set([...source.matchAll(/(?:^|[;{\n])\s*(?:transition(?:-property|-duration|-timing-function)?|animation(?:-name|-duration|-timing-function)?)\s*:\s*([^;{}\n]+)/gm)].map(m=>m[1].trim()).filter(v=>v.length<300))];const js=[...new Set([...source.matchAll(/\b(requestAnimationFrame|animate\s*\(|gsap\.|spring\s*\(|cubic-bezier\s*\()/g)].map(m=>m[1]))];if(keyframes.length||vue.length||css.length||js.length)motions.push({path:rel,keyframes,vue,css,js})}
const rows=flows.map(([title,steps,query])=>`<article><div><h3>${escape(title)}</h3><p>${escape(steps)}</p></div><a href="./${query.split('?')[0].endsWith('.html')?escape(query):'index.html'+escape(query)}">打开流程</a></article>`).join('');
const galleryRows=gallery.map(([title,query])=>`<article><div><h3>${escape(title)}</h3><p>查看实际组件示例；未匹配的入口仍需实装。</p></div><a href="./gallery/design-system.html?q=${encodeURIComponent(query)}&inventory=1">查找展项</a></article>`).join('');
const inventory=components.map(x=>`<details class="searchable"><summary>${escape(x.path.split('/').pop())}</summary><p>${escape(x.path)}</p><p>${escape(x.events.join(' · ')||'静态展示；需要检查父组件入口')}</p></details>`).join('');
const motion=motions.map(x=>`<details class="searchable"><summary>${escape(x.path.split('/').pop())} <small>${x.keyframes.length+x.vue.length+x.css.length+x.js.length} 项线索</small></summary><p>${escape(x.path)}</p>${[['关键帧',x.keyframes],['Vue 过渡',x.vue],['CSS 参数',x.css],['JS 动效',x.js]].filter(([,v])=>v.length).map(([k,v])=>`<p><b>${k}</b> ${escape(v.join(' · '))}</p>`).join('')}</details>`).join('');
await cp(resolve(ui,'dist-design-system'),resolve(out,'gallery'),{recursive:true});
await writeFile(resolve(out,'coverage.html'),`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Sunday · 全流程验收</title><style>:root{color-scheme:light dark;--bg:#f8f8f8;--surface:#fff;--fg:#242424;--muted:#656565;--line:#dedede} @media(prefers-color-scheme:dark){:root{--bg:#171717;--surface:#232323;--fg:#eee;--muted:#bbb;--line:#444}}*{box-sizing:border-box}body{font:16px/1.55 system-ui,sans-serif;background:var(--bg);color:var(--fg);margin:0}main{max-width:880px;margin:auto;padding:26px 16px 64px}h1{text-align:center;font-size:30px;letter-spacing:-.06em;margin:26px 0 8px}header{text-align:center}header p{color:var(--muted)}nav{display:flex;gap:16px;justify-content:center;flex-wrap:wrap}a{color:inherit;text-decoration:underline;text-underline-offset:3px}h2{font-size:20px;margin-top:32px}article,details.searchable{background:var(--surface);border:1px solid var(--line);border-radius:20px;corner-shape:superellipse(2);padding:14px 18px;margin:8px 0}article{display:flex;gap:12px;align-items:center;justify-content:space-between}article div{min-width:0}article a{white-space:nowrap;background:var(--fg);color:var(--bg);text-decoration:none;border-radius:13px;corner-shape:superellipse(2);padding:9px 12px;font-size:14px}h3{font-size:16px;margin:0 0 4px}p{margin:0;font-size:14px;color:var(--muted);overflow-wrap:anywhere}summary{cursor:pointer;overflow-wrap:anywhere}small{color:var(--muted)}input{font:inherit;width:100%;border:1px solid var(--line);background:var(--surface);border-radius:16px;corner-shape:superellipse(2);padding:12px}details>p{margin:8px 0}.warn{padding:14px 0;color:var(--muted);text-align:center}</style><main><header><nav><a href="./index.html">返回体验站</a><a href="./gallery/design-system.html">所有组件展厅</a><a href="./gallery/design-system.html?category=动效">动画展厅</a></nav><h1>全流程验收</h1><p>真实产品组件、独立模拟数据、完整覆盖索引</p><p class="warn">交互预览不代表真实设备或执行链已经验收。待接入和原生限定项不标为通过。</p></header><h2>01 · 从实际操作出发（${flows.length} 条）</h2>${rows}<h2>02 · 页面与能力索引（${gallery.length} 类）</h2>${galleryRows}<h2>03 · 必须原生实测</h2>${native.map(([name,text])=>`<article><div><h3>${name}</h3><p>${text}</p></div></article>`).join('')}<h2>04 · 源码全面索引</h2><p>静态发现 ${components.length} 个 Vue 文件、${motions.length} 个动效相关文件。事件与动画参数是盘点线索，不是逐项运行通过结果；遗漏的预览继续补齐。</p><input id="filter" placeholder="搜索组件、交互或动画名称" aria-label="搜索全量索引"><details><summary>组件及事件（${components.length}）</summary>${inventory}</details><details><summary>动画及过渡（${motions.length}）</summary>${motion}</details></main><script>document.getElementById('filter').addEventListener('input',e=>{const q=e.target.value.toLowerCase();for(const el of document.querySelectorAll('.searchable')){el.hidden=!el.textContent.toLowerCase().includes(q);if(q&&!el.hidden){el.parentElement.open=true}}})</script></html>`,'utf8');
await writeFile(resolve(out,'coverage.json'),JSON.stringify({flows,gallery,native,components,motions},null,2));console.log(JSON.stringify({flows:flows.length,groups:gallery.length,components:components.length,motionFiles:motions.length,keyframes:motions.reduce((n,x)=>n+x.keyframes.length,0)}));
