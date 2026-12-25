/* The live shell is independent of the self-contained activity export. */
(function () {
  "use strict";
  const html = htm.bind(React.createElement);
  const {useState, useEffect, useRef} = React;
  const paths = {
    screenshots:"M2 4h20v13H2zM8 21h8m-4-4v4M7 8h3m4 5h3",
    overview:"M3 4h7v7H3zM14 4h7v4h-7zM3 15h7v5H3zM14 12h7v8h-7z",
    activity:"M2 12h5l3-8 4 16 3-8h5",
    analyst:"M12 3q1 8 9 9-8 1-9 9-1-8-9-9 8-1 9-9ZM19 2v5m-2.5-2.5h5",
    mail:"M3 5h18v14H3z M3 6l9 7 9-7",
    sensors:"M12 10a2 2 0 1 1 0 4 2 2 0 1 1 0-4M8 7a6.5 6.5 0 0 0 0 10m8-10a6.5 6.5 0 0 1 0 10M5 4a10.5 10.5 0 0 0 0 16M19 4a10.5 10.5 0 0 1 0 16",
    privacy:"M12 2 3 6v5q0 7 9 11 9-4 9-11V6L12 2ZM8 12l3 3 5-6",
    clock:"M12 2a10 10 0 1 0 0 20 10 10 0 1 0 0-20zm0 5v5l4 2",
    arrow:"M5 12h14m-6-6 6 6-6 6", plus:"M12 5v14M5 12h14",
    bell:"M5 10a7 7 0 0 1 14 0c0 4 1 5 2 7H3c1-2 2-3 2-7M10 20a2.4 2.4 0 0 0 4 0",
    refresh:"M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
    device:"M3 4h18v13H3z M8 21h8m-4-4v4", send:"m3 10 18-7-7 18-3-8-8-3Zm8 3L21 3",
    inbox:"M3 13l3-9h12l3 9v7H3v-7zm0 0h5l2 3h4l2-3h5",
    focus:"M3 8V3h5m8 0h5v5m0 8v5h-5m-8 0H3v-5m9-8a4 4 0 1 0 0 8 4 4 0 1 0 0-8",
    check:"m4 12 5 5L20 6", close:"m5 5 14 14m0-14L5 19",
    menu:"M3 6h18M3 12h18M3 18h18"
  };
  function Icon({name, size=18}) {
    return html`<svg width=${size} height=${size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d=${paths[name] || paths.sensors}/></svg>`;
  }
  const labels = {overview:"概览", activity:"桌面活动", analyst:"AI 分析", mail:"电子邮件", sensors:"感知器", privacy:"权限管理"};
  const stateNames = {disabled:"已关闭",waiting:"等待采样",running:"采集中", offline:"未运行", paused:"已暂停", ready:"已配置", empty:"未接入", partial:"需检查", error:"读取异常", hidden:"已隐藏", read:"已读取", unavailable:"暂不可用", empty_cache:"本机缓存为空"};
  function Status({state}) {
    return html`<span className=${"fl-state is-"+state}><i/>${stateNames[state] || "未知"}</span>`;
  }
  function stamp(s) {
    return s ? new Date(s).toLocaleString("zh-CN", {month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}) : "尚未读取";
  }
  function duration(seconds) {
    const m = Math.floor(seconds/60);
    return m >= 60 ? Math.floor(m/60)+" 小时 "+(m%60)+" 分" : m ? m+" 分钟" : seconds>0 ? "< 1 分钟" : "0 分钟";
  }
  function go(route) { location.hash = route; }
  function currentRoute() {
    const name = location.hash.slice(1);
    if (/^activity\/\d{4}-\d{2}-\d{2}$/.test(name)) return "activity";
    return Object.hasOwn(labels, name) ? name : "overview";
  }
  async function get(url, signal) {
    const res = await fetch(url,{cache:"no-store",signal});
    if (res.status===404) throw new Error("当前看板服务仍在运行旧版代码。请在项目目录运行 python -m focusledger report，打开新版看板。");
    if (!res.ok) throw new Error((await res.json()).error || "无法读取本机数据。");
    return res.json();
  }
  function useResource(url, revision, interval=0) {
    const [res, setRes] = useState({});
    useEffect(() => {
      if (!url) { setRes({}); return; }
      let timer;
      const c = new AbortController();
      async function load() {
        try {
          const data = await get(url,c.signal);
          if (!c.signal.aborted) setRes({data,url});
        } catch (e) {
          if (!c.signal.aborted) setRes({error:e.message,url});
        }
        if (!c.signal.aborted && interval) timer = setTimeout(load,interval);
      }
      load();
      return () => { c.abort(); clearTimeout(timer); };
    },[url,revision,interval]);
    return res.url === url ? res : {};
  }
  function Card({title, extra, children, kind=""}) {
    return html`<section className=${"fl-card "+kind}><div className="fl-row fl-head"><h2>${title}</h2>${extra}</div>${children}</section>`;
  }
  function Link({to, label}) {
    return html`<a className="fl-link" href=${"#"+to}>${label}<${Icon} name="arrow" size=${15}/></a>`;
  }
  function Metric({name, icon, value, sub, to}) {
    return html`<a className=${"fl-metric tone-"+icon} href=${"#"+to}>
      <span><${Icon} name=${icon}/>${name}</span><strong>${value}</strong><small>${sub}</small></a>`;
  }
  function Note({children}) { return html`<div className="fl-note">${children}</div>`; }

  function Chart({rows, mail=false}) {
    const [hover, choose] = useState(null);
    const limit = Math.max(mail?4:60,...rows.map(r=>r.total));
    const top = mail ? Math.ceil(limit/4)*4 : Math.ceil(limit/60)*60;
    const fmt = n => mail ? n+" 封" : duration(n*60);
    const day = hover == null ? null : rows[hover];
    const interval = Math.ceil(rows.length/(rows.length<=7 ? 7 : 8));
    return html`<div className="fl-chart">
      <div className="fl-key"><span><i/>${mail?"收件":"有效专注"}</span>
        <span><i/>${mail?"发件":"其他记录时间"}</span>${mail && rows.some(r=>r.other) && html`<span><i/>方向未知</span>`}
      </div>
      <div className="fl-plot" onMouseLeave=${()=>choose(null)}>
        ${[0,1,2,3,4].map(i=>html`<div key=${i} className="fl-line" style=${{bottom:i*25+"%"}}><span>${Math.round(top*i/4)}${mail?"":"m"}</span></div>`)}
        ${rows.map((r,i)=>html`<div className="fl-col" key=${i} tabIndex="0" aria-label=${r.label+" "+fmt(r.total)}
          onMouseEnter=${()=>choose(i)} onFocus=${()=>choose(i)} onBlur=${()=>choose(null)} onClick=${()=>choose(i)}>
          <div className="fl-stick" style=${{height:(100*r.total/top)+"%"}}>
            ${[r.a,r.b,r.other||0].map((n,j)=>n>0 && html`<i key=${j} className=${"series-"+j} style=${{height:100*n/r.total+"%"}}/>`)}
          </div>
          ${i%interval===0 && html`<small className=${i%(interval*2)?"fl-alt":""}>${r.tick}</small>`}
        </div>`)}
        ${day && html`<div className="fl-chart-tip" style=${{left:Math.min(84,Math.max(16,(hover+.5)/rows.length*100))+"%"}}>
          <b>${day.label}</b><br/>${mail?"收件 "+day.a+" · 发件 "+day.b+(day.other?" · 未知 "+day.other:""):"专注 "+fmt(day.a)+" · 共 "+fmt(day.total)}
        </div>`}
      </div>
    </div>`;
  }
  function Overview({sensors}) {
    const act=sensors.find(s=>s.id==="activity"), inbox=sensors.find(s=>s.id==="mail");
    const a=act?.summary, m=inbox?.summary;
    const incomplete=m?.linked_count>0 && (m.synced_today??0)<m.linked_count;
    const mailValue=key=>{
      if (!m?.account_count) return "—";
      const count=m.totals[key];
      return incomplete && count===0 ? "—" : count;
    };
    const coverage=incomplete ? "今日已同步 "+(m.synced_today??0)+"/"+m.linked_count+" 个账号" : null;
    const hourly=(a?.hours || []).map((h,i)=>({label:i+":00 – "+(i+1)+":00",tick:String(i).padStart(2,"0")+":00",
      a:h.focus/60,b:Math.max(0,h.tracked-h.focus)/60,total:h.tracked/60}));
    const peak=hourly.reduce((p,r)=>!p||r.a>p.a?r:p,null);
    const hint=s=>s?.state==="error"?"数据暂不可用":"概览已隐藏";
    return html`<div className="fl-stack">
      <section className="fl-metrics">
        <${Metric} name="有效专注" icon="focus" value=${a?duration(a.focus):"—"} sub=${a?(a.tracked?"占记录时间的 "+Math.round(a.focus/a.tracked*100)+"%":"等待今天的记录"):hint(act)} to="activity"/>
        <${Metric} name="桌面记录" icon="clock" value=${a?duration(a.tracked):"—"} sub=${a?a.app_count+" 个前台应用":hint(act)} to="activity"/>
        <${Metric} name="今日收件" icon="inbox" value=${mailValue("inbox")} sub=${coverage || (m?(m.account_count?m.account_count+" 个账号 · 本地记录":"接入第一个邮箱"):hint(inbox))} to="mail"/>
        <${Metric} name="今日发件" icon="send" value=${mailValue("sent")} sub=${incomplete?"数据不全 · 查看同步状态":m?(m.linked_count?m.last_read?"上次读取 "+stamp(m.last_read):"等待首次同步":m.account_count?"来自本地导入":"尚未接入"):hint(inbox)} to="mail"/>
      </section>
      <div className="fl-cols">
        <${Card} title="今天的活动节奏" extra=${html`<${Link} to="activity" label="时间线"/>`}>
          ${a ? html`<${Chart} rows=${hourly}/><p className="fl-caption">${peak?.a>0?"专注最多的时段为 "+peak.label+"，累计 "+duration(peak.a*60)+"。":"今天还没有有效专注记录。"}</p>` : html`<${Note}>${hint(act)} · <a href="#privacy">查看权限</a></${Note}>`}
        </${Card}>
        <${Card} title="常用应用" extra=${html`<small>按前台时长</small>`}>
          ${a?.apps.length ? html`<div className="fl-ranking">${a.apps.map((app,i)=>html`<div key=${app.name}>
            <div className="fl-row"><span title=${app.name}>${app.name.replace(/\.exe$/i,"")}</span><small>${duration(app.seconds)}</small></div>
            <div className="fl-track"><i style=${{width:100*app.seconds/Math.max(1,a.apps[0].seconds)+"%",opacity:1-i*.105}}/></div>
          </div>`)}</div>` : html`<${Note}>${a?"暂无应用记录":hint(act)}</${Note}>`}
        </${Card}>
      </div>
      <${Card} title="感知器状态" extra=${html`<${Link} to="sensors" label="管理感知器"/>`}>
        ${sensors.map(s=>html`<a key=${s.id} className="fl-sensor-line" href=${"#"+(labels[s.id]?s.id:"sensors")}>
          <span className="fl-glyph"><${Icon} name=${s.id}/></span><strong>${s.name}</strong>
          <span className="fl-desc">${s.id==="mail"?"手动同步 · 仅在本机保存收发元数据":s.description}</span>
          <${Status} state=${s.state}/><${Icon} name="arrow" size=${16}/>
        </a>`)}
      </${Card}>
    </div>`;
  }

  const descriptions = {
    suggestions:["主动提示","只根据允许展示的本机统计提示缺失记录、用时和邮件动态。不会自动查信。"],
    overview:["在概览展示","允许首页显示今天的统计和趋势。"],
    history:["查看本地邮箱记录","关闭后，首页、邮箱详情和看板同步都会停止访问邮件数据。"],
    control:["控制桌面采集","允许从看板暂停和恢复采集，不影响托盘和命令行。"],
    outlook:["手动访问经典版 Outlook","允许手动查找、绑定和同步。查信还需单独启用下方的 AI 只读权限。"],
    screen_review:["AI 只读看图","在 AI 分析询问今天或昨天的活动时，允许选中的本机视觉模型读取最多 12 张缓存截图，可能包括副屏和私人信息。仅在本机推理，不调用工具。画面解读临时显示，不写入历史或记忆。"],
    analyst:["AI 只读查信","仅在明确询问邮件时查已绑定账号。允许本地模型读取标题、收发人及按需提取的正文片段。需要同时启用本地历史和手动访问。"]
  };
  function Toggle({sensor, name, run, busy}) {
    const yes=sensor.permissions[name], [title,subtitle]=descriptions[name] || [name,""];
    const blocked=name!=="history" && sensor.permissions.history===false;
    return html`<div className="fl-lineitem"><div><b>${title}</b><p>${subtitle}</p></div>
      <button className="fl-switch" role="switch" aria-label=${sensor.name+" · "+title} aria-checked=${yes}
        disabled=${busy || blocked} onClick=${()=>run(sensor.id,"permission",{name,enabled:!yes})}><i/></button></div>`;
  }
  function ScreenControl({sensor:s,run,busy}) {
    const [interval,setIntervalSeconds]=useState(s.interval);
    const [days,setDays]=useState(s.days);
    const [limit,setLimit]=useState(s.limit_mb);
    const [primary,setPrimary]=useState(s.primary_only);
    const enabled=s.enabled, count=s.count||0, used=(s.bytes||0)/1048576;
    const reasons={privacy:"隐私保护或锁屏，已跳过",idle:"空闲中，已跳过",space:"磁盘可用空间不足 1 GiB",error:"截图失败，稍后自动重试",unchanged:"画面没有明显变化",saved:"已保存变化画面"};
    const status=s.state==="offline"?"请启动桌面采集器":s.state==="waiting"?"等待首次采样。旧版采集器需重启。":s.state==="paused"&&!["privacy","idle"].includes(s.result)?"已随桌面采集暂停":reasons[s.result];
    function save() {
      const target=primary?"仅主屏":"所有已连接及后续接入的屏幕";
      const prompt="允许 FocusLedger 随桌面采集器持续截取"+target+"？\n每 "+interval+" 秒采样，最多 "+days+" 天 / "+limit+" MiB。重启后保持开启。\n画面可能含邮件、密码或通知。缩减限额将立即移除较早的截图。";
      if(window.confirm(prompt))run(s.id,"configure",{consent:true,interval,days,limit_mb:limit,primary_only:primary});
    }
    function field(label,value,options,set,unit){
      return html`<label>${label}<select aria-label=${label} value=${value} disabled=${busy} onChange=${e=>set(Number(e.target.value))}>
        ${options.map(v=>html`<option key=${v} value=${v}>${unit==="MiB"&&v===65536?"64 GiB":v+" "+unit}</option>`)}
      </select></label>`;
    }
    if(s.state==="unavailable"&&!count)return html`<${Note}>目前支持 Windows 桌面。<//>`;
    if(s.enabled===undefined)return html`<${Note}>本地截图库暂不可用。可先在托盘暂停桌面采集。<//>`;
    return html`<div className="fl-screen">
      <div className="fl-lineitem"><div><b>${(s.displays||[]).map((m,i)=>(m.primary?"主屏":"副屏 "+i)+" · "+m.width+" × "+m.height).join("　")||"未检测到屏幕"}</b>
        <p>${enabled?(primary===s.primary_only?(s.primary_only?"仅主屏":"所有屏幕"):"设置尚未保存")+" · "+(status||"等待采样"):"已关闭，已有画面按保留策略清理。"}${s.last?"　最近观察 "+stamp(s.last):""}</p></div>
        ${enabled&&html`<button className="fl-btn warn" disabled=${busy} onClick=${()=>run(s.id,"disable",{})}>停止截图</button>`}</div>
      <div className="fl-screen-storage"><div className="fl-screen-number"><b>${count.toLocaleString()} 张</b><span>${used.toFixed(1)} / ${s.limit_mb} MiB</span></div>
        <div className="fl-track"><i style=${{width:Math.min(100,100*used/s.limit_mb)+"%"}}/></div>
        <small>${(s.counts||[]).map(x=>x.display.split("\\").pop()+" · "+x.count+" 张").join("　")||"各屏独立去重，静止画面只更新观察时间"}</small></div>
      <div className="fl-actions fl-screen-options">
        <label>采集范围<select aria-label="采集范围" value=${primary?"one":"all"} disabled=${busy} onChange=${e=>setPrimary(e.target.value==="one")}>
          <option value="all">所有屏幕</option><option value="one">仅主屏</option></select></label>
        ${field("采样间隔",interval,[1,5,15,30,60,120],setIntervalSeconds,"秒")}
        ${field("保留时长",days,[1,3,7,14],setDays,"天")}
        ${field("总空间上限",limit,[256,512,1024,2048,4096,65536],setLimit,"MiB")}
      </div>
      ${interval<=5&&html`<p>每 ${interval} 秒检查一次。每块屏幕与上次保存的画面比较，静止时只更新时间。视频和游戏会更快用满容量。</p>`}
      ${s.archive_bound&&html`<p>已绑定外置归档。此处仅统计和清空本机缓存，外置副本单独保留。同步时按 365 天或 1 TB 清理，自动同步需另设计划任务。</p>`}
      <p>图片用当前 Windows 账户加密保存。锁屏、空闲和识别出的敏感窗口会跳过，无法保证过滤所有敏感内容。可在托盘暂停采集或回看。默认不送入 AI。可在权限管理开启本机看图，截图不进入 MCP 或导出报告。</p>
      <div className="fl-actions"><button className="fl-btn primary" disabled=${busy||s.state==="unavailable"} onClick=${save}>${enabled?"应用设置":"开启本机截图"}</button>
        ${count>0&&html`<button className="fl-btn quiet" disabled=${busy} onClick=${()=>{if(window.confirm("停止截图并清空本机截图缓存？无法撤销，外置归档会保留。"))run(s.id,"clear",{confirm:"clear-screenshots"})}}>停止并清空截图</button>`}
      </div>
    </div>`;
  }

  function Manage({sensors, run, busy, privacy}) {
    const [duration,setDuration]=useState("15");
    return html`<div className="fl-stack">
      ${sensors.map(s=>html`<${Card} key=${s.id} title=${s.name} extra=${html`<${Status} state=${s.state}/>`}>
        ${s.id==="screenshots" && !privacy ? html`<${ScreenControl} key=${s.rev||0} sensor=${s} run=${run} busy=${busy}/>` : privacy ? Object.keys(s.permissions).map(name=>html`<${Toggle} key=${name} name=${name} sensor=${s} run=${run} busy=${busy}/>`)
        : html`<div className="fl-lineitem"><div><b>${s.description}</b>
          <p>${s.id==="activity"?"最后心跳 "+(s.heartbeat?stamp(s.heartbeat):"暂无")+" · 每 "+s.interval+" 秒采样"+(s.pause_until?" · "+(s.pause_until==="forever"?"暂停至手动恢复":"暂停至 "+stamp(s.pause_until)):""):
           s.id==="mail"?"统计只保存收发元数据。AI 查信按单独授权临时读取内容。":""}</p></div>
          <div className="fl-actions">
          ${s.id==="activity" && s.permissions.control && (s.pause_until ?
            html`<button className="fl-btn" disabled=${busy} onClick=${()=>run(s.id,"resume",{})}>解除暂停</button>` :
            html`<select aria-label="暂停时长" value=${duration} onChange=${e=>setDuration(e.target.value)}>
              <option value="15">15 分钟</option><option value="60">1 小时</option><option value="tomorrow">至明天</option><option value="forever">至手动恢复</option></select>
              <button className="fl-btn" disabled=${busy} onClick=${()=>run(s.id,"pause",{duration})}>暂停采集</button>`)}
          ${labels[s.id] && html`<${Link} to=${s.id} label=${s.id==="mail"?"管理邮箱":"查看记录"}/>`}
          </div></div>`}
      </${Card}>`)}
      <${Note}>${privacy?"上述权限只约束看板的新接口。关闭概览不会停止采集或删除历史，也不更改命令行、MCP 和原有分析功能。AI 查信不调用其他工具，不写入记忆，不能发信。已显示的查询结果请刷新页面清除。":"桌面采集由本机进程运行，解除暂停不会启动已停止的进程。邮箱使用独立的本地数据库。"}
        ${!privacy && html`<a href="#privacy">管理看板权限 →</a>`}</${Note}>
    </div>`;
  }
  function Mail({sensor,run,busy,revision}) {
    const [days,setDays]=useState(7), [selected,select]=useState("");
    const [discovery,setDiscovery]=useState(null), [code,setCode]=useState(""), [name,setName]=useState("");
    const [forget,setForget]=useState(""), [confirmed,confirm]=useState("");
    const enabled=sensor.permissions.history, allowed=sensor.permissions.outlook;
    const {data,error}=useResource(enabled?"/api/sensors/mail?days="+days:null,revision,30000);
    useEffect(()=>{if(!allowed||!enabled){setDiscovery(null);setCode("");setName("");}},[allowed,enabled]);
    if (!enabled) return html`<${Note}>本地邮箱记录已隐藏。<a href="#privacy">查看权限 →</a></${Note}>`;
    if (!data) return html`<${Note}>${error || "正在读取本地统计…"}</${Note}>`;
    const accounts=data.accounts, current=accounts.find(a=>a.alias===selected);
    const targets=current?[current]:accounts;
    const rows=data.dates.map((d,i)=>{
      const total=key=>targets.reduce((sum,a)=>sum+a.daily[i][key],0);
      const a=total("inbox"),b=total("sent"),other=total("unknown");
      return {label:d,tick:d.slice(5).replace("-","/"),a,b,other,total:a+b+other};
    });
    const sum=k=>rows.reduce((n,r)=>n+r[k],0);
    const periods=["凌晨 00–06","早上 06–12","下午 12–18","晚上 18–24"].map((label,i)=>({
      label, inbox:targets.reduce((n,a)=>n+a.periods[i].inbox,0),
      sent:targets.reduce((n,a)=>n+a.periods[i].sent,0)
    }));
    const linked=targets.some(a=>a.linked);
    const empty=targets.filter(a=>a.last_scan?.state==="empty_cache").map(a=>a.alias);
    const sync=alias=>run("mail","sync",alias?{days,alias}:{days});
    async function discover() {
      const result=await run("mail","discover",{});
      if (result) {setDiscovery(result);setCode("");}
    }
    async function link(e) {
      e.preventDefault();
      const result=await run("mail","link",{alias:name,code});
      if (result) {select(name);setDiscovery(null);setName("");setCode("");}
    }
    async function remove() {
      if (confirmed!==forget) return;
      if (await run("mail","forget",{alias:forget,confirm:confirmed})) {
        if (selected===forget) select("");
        setForget("");confirm("");
      }
    }
    return html`<div className="fl-stack">
      <div className="fl-row fl-wrap">
        <div className="fl-actions">
          <select aria-label="邮箱账号" value=${current?.alias||""} onChange=${e=>select(e.target.value)}>
            <option value="">全部账号</option>${accounts.map(a=>html`<option key=${a.alias} value=${a.alias}>${a.alias}</option>`)}
          </select>
          <div className="fl-segments">${[7,14,28,90].map(n=>html`<button key=${n} aria-pressed=${n===days}
            onClick=${()=>setDays(n)}>${n} 天</button>`)}</div>
        </div>
        ${allowed && html`<div className="fl-actions"><button className="fl-btn" disabled=${busy} onClick=${discover}>
          <${Icon} name="plus" size=${16}/>添加账号</button>
          ${linked && html`<button className="fl-btn primary" disabled=${busy} onClick=${()=>sync(current?.alias)}>
          <${Icon} name="refresh" size=${16}/>${busy?"处理中…":current?"同步此账号":"同步全部"}</button>`}</div>`}
      </div>
      ${!allowed && html`<div className="fl-card fl-callout"><${Toggle} sensor=${sensor} run=${run} busy=${busy} name="outlook"/></div>`}
      ${allowed && discovery && html`<${Card} title="选择已登录的邮箱" extra=${html`<button className="fl-btn" onClick=${()=>setDiscovery(null)}>关闭</button>`}>
        ${discovery.stores.length ? html`<form className="fl-actions" onSubmit=${link}>
          <select required aria-label="Outlook 账号" value=${code} onChange=${e=>setCode(e.target.value)}><option value="">选择邮箱</option>
          ${discovery.stores.map(s=>html`<option key=${s.code} value=${s.code} disabled=${!!s.alias}>${s.display} · ${s.alias ? "已绑定 "+s.alias : s.code.slice(-4)}</option>`)}</select>
          <input required aria-label="本机别名" placeholder="本机别名，如 school" value=${name} maxLength="48"
           onChange=${e=>setName(e.target.value)} />
          <button className="fl-btn primary" disabled=${busy||!code||!/^[a-z0-9][a-z0-9_-]{0,47}$/.test(name)}>绑定账号</button>
        </form>` : html`<p>没有可用的独立账号。请在经典版 Outlook 中完成登录。</p>`}
        <p className="fl-caption">别名以小写字母或数字开头，可含下划线和短横线。绑定后需手动同步。已跳过 ${discovery.unavailable_or_shared} 个共享或不可用存储。</p>
      </${Card}>`}
      ${empty.length>0 && html`<${Note}>${empty.join("、")} 的本地收件箱和已发送文件夹为空。可在经典版 Outlook 确认邮件已下载后再同步。统计可能不完整。</${Note}>`}
      ${accounts.length ? html`<${Card} title="收发趋势" extra=${html`<small>${data.dates[0]} — ${data.dates.at(-1)}</small>`}>
        <div className="fl-counts"><span>收件 <b>${sum("a")}</b></span><span>发件 <b>${sum("b")}</b></span>
          ${sum("other")>0 && html`<span>方向未知 <b>${sum("other")}</b></span>`}
          <span>有收发记录 <b>${rows.filter(r=>r.a+r.b>0).length}</b> 天</span></div>
        <${Chart} rows=${rows} mail=${true}/>
        <div className="fl-periods">${periods.map(p=>html`<div key=${p.label}>
          <small>${p.label}</small><span><b>${p.inbox}</b> 收 · <b>${p.sent}</b> 发</span>
        </div>`)}</div>
        <p className="fl-caption">包含今天的 ${days} 个本地自然日，仅统计已导入的记录。没有记录的日期可能尚未同步。</p>
      </${Card}>`:html`<${Note}>尚无邮箱记录。请先在 Windows 经典版 Outlook 登录，允许手动访问后点击「添加账号」。也可通过命令行导入 EML 或 MBOX。</${Note}>`}
      ${accounts.length>0 && html`<${Card} title="邮箱账号" extra=${html`<small>${data.linked_count} 个 Outlook · ${accounts.length-data.linked_count} 个导入来源</small>`}>
        ${accounts.map(a=>{
          const scan=a.last_scan, count=k=>a.daily.reduce((n,v)=>n+v[k],0);
          return html`<div className="fl-lineitem" key=${a.alias}><div>
            <div className="fl-actions"><b>${a.alias}</b><small>${a.linked?"经典版 Outlook":"本地导入"}</small>
            ${scan && html`<${Status} state=${scan.state}/>`}</div>
            <p>收件 ${count("inbox")} · 发件 ${count("sent")}${a.linked?"　上次完整读取 "+stamp(a.last_read):""}</p>
            ${scan && html`<p>最近尝试 ${stamp(scan.at)} · ${scan.days} 天${scan.state==="empty_cache"?" · 本机没有缓存的邮件":scan.state!=="read"?" · 请检查经典版 Outlook 的登录与文件夹状态":""}</p>`}
          </div>
          ${forget===a.alias ? html`<div className="fl-danger">
            <p>永久删除此账号在 FocusLedger 的绑定和全部本地收发记录。原邮箱保持不变。</p>
            <div className="fl-actions"><input aria-label="确认别名" placeholder=${"输入 "+a.alias+" 确认"} value=${confirmed} onChange=${e=>confirm(e.target.value)}/>
            <button className="fl-btn warn" disabled=${busy||confirmed!==a.alias} onClick=${remove}>确认移除</button>
            <button className="fl-btn" onClick=${()=>setForget("")}>取消</button></div></div>` :
          html`<div className="fl-actions">
          ${a.linked && allowed && html`<button className="fl-btn" disabled=${busy} onClick=${()=>sync(a.alias)}>同步</button>`}
          <button className="fl-btn quiet" disabled=${busy} onClick=${()=>{setForget(a.alias);confirm("");}}>移除</button></div>`}</div>`;
        })}
      </${Card}>`}
      <${Note}>Outlook 数据来自本机的收件箱和已发送文件夹。成功读取缓存无法保证服务器已同步，也无法确认哪些邮件已读。</${Note}>
    </div>`;
  }

  function Workspace({Activity, postJson}) {
    const [route,setRoute]=useState(currentRoute), [rev,refresh]=useState(0);
    const [busy,setBusy]=useState(false), [notice,notify]=useState(null);
    const [menu,setMenu]=useState(false);
    const [reminders,setReminders]=useState(false);
    const bell=useRef(null);
    function closeReminders(){setReminders(false);bell.current?.focus();}
    useEffect(()=>{
      if(!reminders) return;
      function escape(e){if(e.key==="Escape" && !e.isComposing) closeReminders();}
      window.addEventListener("keydown",escape);
      return ()=>window.removeEventListener("keydown",escape);
    },[reminders]);
    const lock=useRef(false);
    const [draft,setDraft]=useState("");
    const catalog=useResource(route==="overview"||route==="analyst"?"/api/overview":"/api/sensors",rev,30000);
    const sensors=catalog.data?.sensors || [];
    useEffect(()=>{
      function navigate(){ setRoute(currentRoute());setMenu(false);setReminders(false);notify(null);window.scrollTo(0,0); }
      window.addEventListener("hashchange",navigate);
      return ()=>window.removeEventListener("hashchange",navigate);
    },[]);
    useEffect(()=>{document.title=labels[route]+" · FocusLedger";},[route]);
    async function run(sensor,action,body) {
      if (lock.current) return;
      lock.current=true; setBusy(true); notify(null);
      try {
        const result=await postJson("/api/sensors/"+sensor+"/"+action,body);
        let message={configure:"已保存截图设置。",disable:"已停止截图，已存画面保留。",clear:"已停止并清空截图。",pause:"已请求暂停采集。",resume:"暂停已解除。",link:"已绑定，请点击同步获取邮件统计。",forget:"已移除此账号的本地记录。",permission:"已保存看板权限。"}[action];
        let warn=false;
        if (action==="sync") {
          message=Object.entries(result).map(([name,r])=>{
            if (r.state!=="read") warn=true;
            return name+" · "+stateNames[r.state]+" · 新增 "+(r.added||0)+" 条";
          }).join("　");
        }
        if (message) notify({message,warn});
        return result;
      } catch (err) {
        const msg=String(err.message||err);
        notify({warn:true,message:/Open classic Outlook|Outlook account list/.test(msg)?"请打开 Windows 经典版 Outlook 并完成登录，再重试。":
          /already linked|already in use/.test(msg)?"这个别名或邮箱已绑定，请核对现有账号。":msg});
      } finally {
        lock.current=false;setBusy(false);refresh(x=>x+1);
      }
    }
    function nav(key, title) {
      return html`<a key=${key} href=${"#"+key} aria-current=${route===key?"page":undefined} onClick=${()=>setMenu(false)}>
        <${Icon} name=${key}/>${title||labels[key]}</a>`;
    }
    const loading=html`<${Note}>${catalog.error||"正在读取本机数据…"}</${Note}>`;
    const info=catalog.data?.updated;
    const date=info ? new Date(info) : new Date();
    const mail=sensors.find(s=>s.id==="mail");
    const act=sensors.find(s=>s.id==="activity");
    const shared={sensors,run,busy,revision:rev};
    const suggestions=sensors.filter(s=>s.suggestion);
    function draftQuestion(text) {
      setDraft(text);
      if (route!=="analyst") go("analyst");
    }
    const showBell=route==="overview"||route==="analyst";
    const tips=showBell && reminders && html`<section className="fl-reminders" id="fl-reminders" aria-label="主动提示">
      <div className="fl-row">
        <strong>主动提醒</strong>
        <button type="button" className="fl-btn quiet" aria-label="收起提醒" onClick=${closeReminders}><${Icon} name="close" size=${16}/></button>
      </div>
      ${!suggestions.length && html`<div className="fl-caption">${catalog.error || (catalog.data?"目前没有新提醒":"正在读取提醒…")}</div>`}
      ${suggestions.map(s=>{
        const tip=s.suggestion;
        return html`<div key=${s.id} className="fl-reminder">
          <span className="fl-glyph"><${Icon} name=${s.id}/></span>
          <div className="fl-reminder-body"><strong>${tip.title}</strong><p>${tip.detail}</p></div>
          <div className="fl-actions">
            <button type="button" className="chip" disabled=${busy}
              title=${tip.question?"填入问题，确认后发送":tip.label}
              onClick=${()=>{setReminders(false);tip.question?draftQuestion(tip.question):go(tip.route);}}>${tip.label}</button>
            <button type="button" className="fl-btn quiet" disabled=${busy}
              onClick=${async()=>{const r=await run(s.id,"dismiss",{});if(r?.dismissed && suggestions.length===1) closeReminders();}}>今天不再提醒</button>
          </div>
        </div>`;
      })}
    </section>`;
    const legacy=route==="activity"||route==="analyst";
    return html`<div className="fl-shell">
      <aside className=${"fl-side"+(menu?" open":"")}>
        <div className="fl-logo"><a href="#overview" onClick=${()=>setMenu(false)}>
          <img src="/static/focusledger.svg" width="32" height="32" alt=""/>
          FocusLedger</a>
          <button aria-label="导航菜单" className="fl-btn" aria-expanded=${menu} onClick=${()=>setMenu(!menu)}><${Icon} name=${menu?"close":"menu"}/></button></div>
        <nav aria-label="工作区">
          <small>工作区</small>${nav("overview")}${nav("analyst")}
          <small>数据来源</small>
          ${(sensors.length?sensors:[{id:"activity"},{id:"mail"}]).filter(s=>s.id==="activity"||s.id==="mail").map(s=>nav(s.id,s.name))}
          <small>系统</small>${nav("sensors","感知器管理")}${nav("privacy")}
        </nav>
        <div className="fl-local"><${Icon} name="device" size=${20}/><div><b>本机工作区</b><small>数据保存在本机</small></div></div>
      </aside>
      <main className="fl-main">
        <header className="fl-top"><div>
          <div className="fl-date">${date.toLocaleDateString("zh-CN",{year:"numeric",month:"long",day:"numeric",weekday:"long"})}</div>
          <h1>${route==="overview"?"今日概览":labels[route]}</h1></div>
          <div className="fl-actions">
            ${act && route==="overview" && html`<${Status} state=${act.state}/>`}
            ${showBell && html`<button type="button" className="fl-btn fl-bell" ref=${bell} aria-expanded=${reminders}
              aria-label=${"主动提醒，"+suggestions.length+" 条"} title="主动提醒" aria-controls=${reminders?"fl-reminders":undefined}
              onClick=${()=>setReminders(v=>!v)}><${Icon} name="bell" size=${17}/>
              ${suggestions.length>0 && html`<span className="fl-bell-count">${suggestions.length}</span>`}</button>`}
            ${!legacy && html`<small>${info?date.toLocaleTimeString("zh-CN",{hour12:false})+" 更新":""}</small>
            <button title="刷新本地数据，不同步邮箱" aria-label="刷新本地数据" className="fl-btn" disabled=${busy}
              onClick=${()=>refresh(x=>x+1)}><${Icon} name="refresh" size=${16}/></button>`}
          </div>
        </header>
        ${notice && html`<div role="status" className=${"fl-message"+(notice.warn?" issue":"")}>${notice.message}
        <button className="fl-btn quiet" aria-label="关闭提示" onClick=${()=>notify(null)}><${Icon} name="close" size=${15}/></button></div>`}
        ${tips}
        ${legacy ? html`<${Activity} key=${route} analyst=${route==="analyst"} screenAllowed=${!!sensors.find(s=>s.id==="screenshots" && s.enabled && s.permissions.screen_review)} draft=${draft} onDraft=${setDraft}/>` :
          !catalog.data ? loading :
          route==="overview"?html`<${Overview} sensors=${sensors}/>` :
          route==="mail"?(mail?html`<${Mail} ...${shared} sensor=${mail}/>`:loading):
          html`<${Manage} ...${shared} privacy=${route==="privacy"}/>`}
      </main>
    </div>`;
  }
  window.FocusLedgerWorkspace=Workspace;
})();
