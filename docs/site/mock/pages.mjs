// 画面の見本。取引先、金額、日付はすべて架空。
const nav=['ホーム','取込','取引の仕訳','仕訳帳','売掛金','証憑','固定資産','帳票','年分の決算','マスタ']
const y=n=>n.toLocaleString('en-US'), neg=n=>'△ '+y(n)
const inp=(v,w,c='')=>`<span class="in ${c}" style="width:${w}px">${v}</span>`
const sel=(v,w)=>inp(v,w,'sel')
const books=(on,body,{closed=false,count=12,h}={})=>({cls:'books',h,html:`
<header><b>確定申告ツール</b><span class="seg"><span class="on">決算</span><span>申告</span></span><span class="lb">年分</span>${sel('2026',84)}<span class="grow"></span><span class="btn s">バックアップ</span></header>
<div class="state"><span>申告の種類 <b>青色</b></span><span>消費税 <b>免税</b></span><span>決算 <b>${closed?'締め済み':'未締め'}</b></span><span>未仕訳 <b>${count} 件</b></span></div>
<div class="wrap"><aside>${nav.map(n=>`<div class="${n===on?'on':''}">${n}${n==='取引の仕訳'&&count?`<i>${count}</i>`:''}</div>`).join('')}</aside><main>${body}</main></div>`})
const filing=(step,body,{v=2,res='<span class="tag ok">最新</span>',fix='未確定',h}={})=>({cls:'filing',h,html:`
<header><b>確定申告ツール</b><span class="seg"><span>決算</span><span class="on">申告</span></span><span class="lb">年分</span>${sel('2026',84)}<span class="grow"></span><span class="btn s">バックアップ</span></header>
<div class="state"><span>申告 <b>${fix}</b></span><span>取り込んだ決算 <b>確定 版 ${v}</b></span><span>決算サービスとの照合 ${res}</span></div>
<div class="wrap"><aside><div class="on">年分の申告</div><div>税マスタ</div></aside><main><h1>2026 年分の申告</h1>
<div class="steps">${['決算','設定','申告情報','計算の確認','確定と書類'].map((n,i)=>`<span class="${i===step?'on':''}">${i+1} ${n}${i<step?'<em>済</em>':''}</span>`).join('')}</div>${body}</main></div>`})

const trend=[['2026-01',980000,60000],['2026-02',1190000,90000],['2026-03',1420000,70000],['2026-04',1610000,120000],['2026-05',1800000,80000],['2026-06',1870000,100000]]
function chart(w,h){
  const L=74,R=96,T=14,B=30,max=2000000,X=i=>L+(w-L-R)*i/(trend.length-1),Y=v=>T+(h-T-B)*(1-v/max)
  const S=[['資産','--s1',d=>d[1],-9],['純資産','--s3',d=>d[1]-d[2],11],['負債','--s2',d=>d[2],0]]
  return `<div class="row sm" style="gap:18px;margin:2px 0 4px">${S.map(([n,c])=>`<span><svg width="20" height="10" style="vertical-align:0"><path d="M0 5h20" stroke="var(${c})" stroke-width="2.5"/></svg> ${n}</span>`).join('')}</div>
<svg width="${w}" height="${h}" style="display:block">${[0,500000,1000000,1500000,2000000].map(v=>`<path d="M${L} ${Y(v)}H${w-R}" stroke="${v?'#e6eaef':'#b9c2cc'}"/><text x="${L-10}" y="${Y(v)+4}" text-anchor="end" font-size="12" fill="#5b6776">${y(v)}</text>`).join('')}
${trend.map((d,i)=>`<text x="${X(i)}" y="${h-8}" text-anchor="middle" font-size="12" fill="#5b6776">${d[0]}</text>`).join('')}
${S.map(([n,c,f,dy])=>{const e=trend.length-1;return `<path d="M${trend.map((d,i)=>X(i)+' '+Y(f(d))).join('L')}" fill="none" stroke="var(${c})" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${X(e)}" cy="${Y(f(trend[e]))}" r="4.5" fill="var(${c})" stroke="#fff" stroke-width="2"/><text x="${X(e)+12}" y="${Y(f(trend[e]))+4+dy}" font-size="13" font-weight="600" fill="#17202b">${n}</text>`}).join('')}</svg>`
}

const masterTabs=`<div class="tabs">${['勘定科目','取引先','仕訳ルール','按分の割合','取込元','明細の形式','税マスタ'].map(t=>`<span class="${t==='明細の形式'?'on':''}">${t}</span>`).join('')}</div>`
const formatSteps=on=>`<div class="steps">${['ファイル','対応づけ','読み取り結果'].map((n,i)=>`<span class="${i===on?'on':''}">${i+1} ${n}${i<on?'<em>済</em>':''}</span>`).join('')}</div>`
const tag=t=>`<span class="tag ac">${t}</span>`

export const pages={
home:books('ホーム',`<h1>ホーム</h1>
<h2>残っている作業</h2>
<table class="todo">${[['未仕訳の取引','12 件','仕訳する',1],['未結付の利用明細','5 件','結び付ける'],['明細の無い期間','2026-06-16 から 2026-06-30','取り込む'],['証憑の無い経費','3 件','確認する']].map(([a,b,c,p])=>`<tr><td style="width:220px">${a}</td><td class="b">${b}</td><td class="n"><span class="btn s ${p?'pri':''}">${c}</span></td></tr>`).join('')}</table>
<h2 style="margin-top:28px">2026 年の状況 <span class="sub sm" style="font-weight:400">6 月 30 日まで。決算の仕訳は含まない</span></h2>
<div style="display:flex;gap:56px;margin:4px 0 6px">${[['売上','1,350,000'],['経費','350,000'],['所得','1,000,000'],['売掛金の残り','220,000']].map(([a,b])=>`<div><div class="lb">${a}</div><div class="fig">${b}</div></div>`).join('')}</div>
<div class="row" style="margin-top:26px"><h2 style="margin:0">資産推移</h2><span class="grow"></span><a>帳票で見る</a></div>${chart(1030,230)}`),

import:books('取込',`<h1>取込</h1>
<div class="row" style="border:1.5px dashed var(--line2);border-radius:8px;padding:14px 18px"><span class="btn">ファイルを選ぶ</span><span class="sub">またはここにドロップ</span></div>
<h2>取込の内容の確認</h2>
<div style="border:1px solid var(--line2);border-radius:8px;padding:18px 22px">
<div class="kv"><span>ファイル</span><span class="b">statement.csv</span><span>形式</span><span>GMO あおぞらネット銀行 全銀協形式 <span class="tag">自動で判定</span></span><span>取込元</span><span>事業用口座（普通預金）</span><span>期間</span><span>2026-01-01 から 2026-03-31</span><span>検証</span><span class="row"><span class="tag ok">残高 一致</span><span class="tag ok">件数 一致</span><span class="tag ok">合計 一致</span></span><span>明細</span><span><b>新しい 12 件</b>　取込済み 3 件</span><span>自動の確定</span><span>2 件</span></div>
<div class="row end" style="margin-top:14px"><span class="btn">やめる</span><span class="btn pri">取り込む</span></div></div>
<h2>取込の履歴</h2>
<table><tr><th>取り込んだ日<th>取込元<th>期間<th class="n">新しい<th class="n">取込済み<th></tr>
<tr><td>2026-02-03<td>事業用口座<td>2026-01-01 〜 2026-01-31<td class="n">3<td class="n">0<td class="n"><a>元のファイル</a></tr>
<tr><td>2026-01-10<td>デビットカード<td>2025-12-01 〜 2025-12-31<td class="n">8<td class="n">0<td class="n"><a>元のファイル</a></tr></table>`,{count:0}),

import_unsupported:books('取込',`<h1>取込</h1>
<div class="row" style="border:1.5px dashed var(--line2);border-radius:8px;padding:14px 18px"><span class="btn">ファイルを選ぶ</span><span class="sub">またはここにドロップ</span></div>
<h2>取込の内容の確認</h2>
<div style="border:1px solid var(--line2);border-radius:8px;padding:18px 22px">
<div class="kv"><span>ファイル</span><span class="b">card-2026-04.csv</span><span>形式</span><span><span class="tag wa">登録されていない形式</span></span><span>見出し</span><span>ご利用日、ご利用先、ご利用金額、支払区分、備考</span></div>
<div class="note in2" style="margin-top:14px">どの列が日付や金額かを一度登録すると、次からは同じ見出しのファイルを自動で見分けます。</div>
<div class="row end" style="margin-top:14px"><span class="btn">やめる</span><span class="btn pri">この CSV の形式を登録する</span></div></div>`,{count:0,h:420}),

similar_lines:books('取込',`<h1>取込</h1>
<h2>同じ明細か確かめてください</h2>
<div class="kv" style="margin-bottom:12px"><span>ファイル</span><span class="b">card-2026-05.csv</span><span>取込元</span><span>架空カード（未払金）</span></div>
<div class="note wa">取り込み済みの明細と似た行が 2 件あります。同じ利用を別の明細として取り込むと、経費が 2 回計上されます。取り込んだ明細は、後から消せません。</div>
${[[3,'2026-04-28','架空クラウド','1,523','架空クラウド','1,500',1],[6,'2026-04-30','架空書店 駅前店','2,750','架空書店','2,750',0]].map(([n,d,p,a,q,b,m])=>`<div style="border:1px solid var(--line2);border-radius:8px;padding:12px 18px;margin-top:14px">
<table><tr><th style="width:170px"><th style="width:130px">日付<th>相手<th class="n" style="width:140px">利用の額</tr><tr><td class="sub">取込済み<td>${d}<td>${q}<td class="n">${b}</tr><tr><td class="sub">ファイルの ${n} 行目<td>${d}<td>${m?p:`<span class="tag wa">${p}</span>`}<td class="n">${m?`<span class="tag wa">${a}</span>`:a}</tr></table>
<div class="row" style="margin-top:12px;gap:26px">${(m?['同じ利用。1,523 円が正しい','同じ利用。1,500 円が正しい','別の利用']:['同じ利用','別の利用']).map((t,i)=>`<span><span class="rd ${m&&i===0?'on':''}"></span> ${t}</span>`).join('')}</div></div>`).join('')}
<div class="row end" style="margin-top:16px"><span class="sub sm">あと 1 件</span><span class="btn">やめる</span><span class="btn off">取り込む</span></div>`,{count:0}),

formats:books('マスタ',`<h1>マスタ</h1>
${masterTabs}
<div class="row" style="margin-bottom:8px"><span class="sub sm">銀行やカードの CSV の、どの列を何として取り込むかの一覧です。</span><span class="grow"></span><span class="btn pri">形式を登録</span></div>
<table><tr><th>名前<th>用途<th>見出し<th>状態<th></tr>
${[['GMO あおぞらネット銀行 全銀協形式','口座の入出金','なし',0],['GMO あおぞらネット銀行 入出金明細（通常の CSV）','口座の入出金','日付、摘要、入金金額 ほか 3 列',0],['GMO あおぞらネット銀行 デビットカードの利用明細','利用明細','利用日、利用内容、金額 ほか 6 列',0],['架空銀行 入出金明細','口座の入出金','お取引日、お引出し、お預入れ ほか 2 列',1],['架空信用金庫','口座の入出金','なし（9 列）',2],['架空カード（2025 年まで）','クレジットカード','利用日、利用店名、利用金額',3]].map(([n,p,h,s])=>`<tr><td class="${s===3?'sub':'b'}">${n}<td style="white-space:nowrap">${p}<td class="sm">${h}<td style="white-space:nowrap">${['<span class="tag">変更できない</span>','<span class="tag ok">取込に使用</span>','<span class="tag">まだ使っていない</span>','<span class="tag">使わない</span>'][s]}<td class="n">${['','<a>写して登録</a>　<a>名前を変更</a>　<a>使わない</a>','<a>写して登録</a>　<a>変更</a>　<a>削除</a>','<a>写して登録</a>　<a>使う</a>'][s]}</tr>`).join('')}</table>
<p class="sub sm">取込に使った形式の対応は変えられません。変えると、同じ取引を 2 回計上することがあるためです。違う読み方にするときは「写して登録」を使います。</p>`,{count:0,h:500}),

format_mapping:books('マスタ',`<h1>明細の形式を登録</h1>
${formatSteps(1)}
<div class="row" style="margin-bottom:14px"><span class="lb">用途</span><span class="rd"></span> 口座の入出金　<span class="rd on"></span> <b>クレジットカード</b>　<span class="rd"></span> 利用明細<span class="lb" style="margin-left:24px">名前</span>${inp('架空カード',220)}</div>
<div class="row" style="margin-bottom:8px"><h2 style="margin:0">card-2026-04.csv</h2><span class="grow"></span><span class="lb">文字コード</span>${sel('Shift_JIS',120)}<span class="lb">見出しの行</span>${sel('2 行目',100)}</div>
<table class="sm" style="border:1px solid var(--line2)"><tr><th style="width:44px"><th>1 列目<br>${tag('日付')}<th>2 列目<br>${tag('相手')}<th class="n">3 列目<br>${tag('金額')}<th>4 列目<br><span class="faint">使わない</span><th>5 列目<br>${tag('摘要')}</tr>
${[[1,'架空カード ご利用明細','','','',''],[2,'ご利用日','ご利用先','ご利用金額','支払区分','備考'],[3,'2026/04/03','架空文具','3,300','1回',''],[4,'2026/04/08','架空クラウド','2,200','1回','月額'],[5,'2026/04/15','架空書店','1,980','1回',''],[0],[8,'合計','','10,670','','']].map(r=>r[0]===0?'<tr><td class="faint" colspan="6" style="text-align:center;padding:2px">2 行を省略</tr>':`<tr class="${r[0]===2?'on b':[1,8].includes(r[0])?'faint':''}"><td class="n faint">${r[0]}${r.slice(1).map((c,i)=>`<td class="${i===2?'n':''}">${c}`).join('')}</tr>`).join('')}</table>
<h2>取り込む項目</h2>
<table><tr><th style="width:150px">項目<th style="width:200px">列<th>読み方<th style="width:190px">3 行目の読み取り</tr>
${[['日付','必須',sel('1 ご利用日',180),sel('2026/04/03（年/月/日）',230),'2026-04-03'],['金額','必須',sel('3 ご利用金額',180),`${sel('1 列で符号つき',150)} ${sel('正の額は利用（出金）',200)}`,'出金 3,300 円'],['相手','',sel('2 ご利用先',180),'','架空文具'],['摘要','',sel('5 備考',180),'','<span class="faint">空</span>'],['確定 / 未確定','',sel('なし',180),'<span class="tag wa">注意</span> <span class="sm">確定した明細のファイルだけを取り込んでください</span>','確定']].map(([a,q,c,r,v])=>`<tr><td><b>${a}</b> ${q?`<span class="tag ac">${q}</span>`:''}<td>${c}<td>${r}<td>${v}</tr>`).join('')}</table>
<div style="margin-top:8px"><a class="sm">ほかの項目（承認番号、端末の番号、外貨の金額、取引区分）</a></div>
<h2>読み飛ばす行</h2>
<div class="row">${sel('1 ご利用日',160)}<span class="lb">が</span>${inp('合計',120)}${sel('と同じ',110)}<span class="sub sm">8 行目が当てはまります</span><span class="grow"></span><span class="btn s">条件を足す</span></div>
<div class="row end" style="margin-top:20px"><span class="btn">やめる</span><span class="btn pri">読み取り結果を確かめる</span></div>`,{count:0}),

format_result:books('マスタ',`<h1>明細の形式を登録</h1>
${formatSteps(2)}
<div class="row" style="gap:44px;margin-bottom:14px"><div><div class="lb">利用（出金）4 件</div><div class="fig">12,650</div></div><div><div class="lb">返金（入金）1 件</div><div class="fig">1,980</div></div><div><div class="lb">期間</div><div class="b" style="line-height:31px">2026-04-03 〜 2026-04-26</div></div></div>
<div class="note in2">カード会社の画面の合計と同じか確かめてください。利用と返金が逆なら、金額の読み方を直します。</div>
<h2>読み取った明細 5 件</h2>
<table><tr><th class="n" style="width:60px">行<th>日付<th>利用 / 返金<th class="n">金額<th>相手<th>摘要</tr>
${[[3,'2026-04-03',0,'3,300','架空文具',''],[4,'2026-04-08',0,'2,200','架空クラウド','月額'],[5,'2026-04-15',0,'1,980','架空書店',''],[6,'2026-04-20',1,'1,980','架空書店','返品'],[7,'2026-04-26',0,'5,170','架空ガス','']].map(([n,d,i,a,p,m])=>`<tr><td class="n faint">${n}<td>${d}<td>${i?'<span class="tag wa">返金</span>':'利用'}<td class="n">${a}<td>${p}<td>${m}</tr>`).join('')}</table>
<h2>読み飛ばした行 2 件</h2>
<table class="sm"><tr><td class="n faint" style="width:60px">1<td>架空カード ご利用明細<td class="sub">見出しより前の行</tr><tr><td class="n faint" style="width:60px">8<td>合計 / 10,670<td class="sub">条件「ご利用日が 合計 と同じ」</tr></table>
<p class="sub sm">サンプルの CSV は保存しません。登録するのは、列の対応と読み方だけです。カードでは、年末に未払いの額の確認が要ります。</p>
<div class="row end"><span class="btn">対応づけに戻る</span><span class="btn pri">登録して、取込に戻る</span></div>`,{count:0}),

posting:books('取引の仕訳',`<h1>取引の仕訳</h1>
<div class="tabs" style="margin-bottom:10px"><span class="on">未仕訳 12</span><span>まとめて仕訳</span><span>仕訳済み</span><span>未結付の利用明細 5</span></div>
<div class="row" style="margin-bottom:14px"><span class="lb">期間</span>${inp('2026-04-01',118)}<span class="sub">〜</span>${inp('2026-05-31',118)}<span class="lb" style="margin-left:14px">検索</span>${inp('相手の名前、摘要',230,'ph')}</div>
<div class="split"><div class="l"><table>
<tr><th style="padding-left:24px">日付<th>相手 / 摘要<th class="n" style="padding-right:18px">金額</tr>
${[['2026-04-10','',-5500,1],['2026-04-10','',-3300],['2026-04-12','',-2468],['2026-04-15','',-12000],['2026-04-18','カクウデンリヨク',-8640],['2026-04-22','',-1764],['2026-04-25','カクウフドウサン',-60000],['2026-05-07','',-4320],['2026-05-11','',-10000],['2026-05-29','カクウシヨウジ',98790]].map(([d,p,a,on])=>`<tr class="${on?'on':''}"><td style="padding-left:24px">${d}<td>${p||'<span class="faint">名前なし</span>'}<td class="n" style="padding-right:18px">${a<0?neg(-a):y(a)}</tr>`).join('')}</table></div>
<div class="r"><div class="row"><span class="b" style="font-size:16px">2026-04-10　出金 5,500 円</span><span class="grow"></span><span class="sub sm">事業用口座　区分: その他</span></div>
<h2 style="margin-top:12px">候補</h2>
<div class="pick"><span class="rd"></span><b>未払金の支払い</b><span class="tag">未決済の負債</span><span class="sub sm"><a>2026-03-31 の仕訳 5</a> で計上した 5,500 円と一致</span></div>
<div class="pick on"><span class="rd on"></span><b>通信費</b><span class="tag ac">証憑</span><span class="sub sm">架空通信の領収書と、金額と日付が一致</span></div>
<div class="note wa">同じ金額の未払金があります。その支払いなら、経費が 2 回計上されます。</div>
<h2>仕訳</h2>
<div class="grid" style="grid-template-columns:40px 170px 90px 112px 1fr"><span class="lb">借方</span>${sel('通信費',170)}${inp('5,500',90,'num')}${sel('課税 10%',112)}<span class="btn s" style="justify-self:end">行を分ける</span>
<span></span>${sel('架空通信',170)}<span class="lb" style="grid-column:3/5"><span class="ck on"></span> 適格請求書あり</span><span></span>
<span></span><span class="lb">按分　${sel('なし',118)}</span><span></span><span></span><span></span>
<span class="lb">貸方</span>${inp('普通預金',170,'fix')}${inp('5,500',90,'num fix')}<span class="sub sm" style="grid-column:4/6">明細の金額で固定</span>
<span class="lb">摘要</span><span style="grid-column:2/6">${inp('4 月分 通信費',480)}</span>
<span class="lb">証憑</span><span style="grid-column:2/6"><a>receipt.pdf</a>　<span class="btn s">追加</span></span></div>
<div class="row" style="margin-top:20px;padding-top:14px;border-top:1px solid var(--line)"><span class="btn s">私的な支出</span><span class="btn s">口座間の移動</span><span class="btn s off">ルールにする</span><span class="grow"></span><span class="btn pri">確定する<kbd>Enter</kbd></span></div>
<div class="sub sm" style="margin-top:8px">相手の名前も摘要も無い取引は、ルールにできません。</div></div></div>`),

bulk:books('取引の仕訳',`<h1>取引の仕訳</h1>
<div class="tabs" style="margin-bottom:10px"><span>未仕訳 12</span><span class="on">まとめて仕訳</span><span>仕訳済み</span><span>未結付の利用明細 5</span></div>
<div class="sub sm" style="margin-bottom:8px">相手の名前の無い 2 件は、まとめられません。<a>1 件ずつ仕訳する</a></div>
<div class="split"><div class="l"><table>
<tr><th style="padding-left:24px">相手<th class="n">件数<th class="n" style="padding-right:18px">合計</tr>
${[['架空文具','2026-04-01 〜 2026-05-20',5,-12500,1],['架空スーパー','2026-04-03 〜 2026-05-28',3,-6900],['架空クラウド','2026-04-10 〜 2026-05-10',2,-6600]].map(([p,d,c,a,on])=>`<tr class="${on?'on':''}"><td style="padding-left:24px">${p}<div class="sub sm">${d}</div><td class="n">${c}<td class="n" style="padding-right:18px">${neg(-a)}</tr>`).join('')}</table></div>
<div class="r"><div class="b" style="font-size:16px">架空文具　出金 5 件　12,500 円</div>
<h2 style="margin-top:12px">取引</h2>
<table><tr><th style="width:30px"><span class="ck"></span><th>日付<th class="n">金額<th>口座 / 摘要</tr>
${[['2026-04-01','1,500',1],['2026-04-14','2,000',1],['2026-04-28','3,000',0],['2026-05-09','2,500',2],['2026-05-20','3,500',1]].map(([d,a,k])=>`<tr><td>${k===2?'':`<span class="ck ${k?'on':''}"></span>`}<td style="white-space:nowrap">${d}<td class="n">${a}<td class="sm">${k===2?'<span class="tag wa">対象外</span> 口座間の移動の可能性があります　<a>1 件ずつ仕訳する</a>':'<span class="sub">事業用口座</span>'}</tr>`).join('')}</table>
<div class="sub" style="margin-top:6px">選んだ 3 件　7,000 円</div>
<h2>仕訳</h2>
<div class="row" style="align-items:flex-start;gap:12px 14px">${[['科目',sel('消耗品費',150)],['税区分',sel('科目の既定',150)],['取引先',sel('架空文具',150)],['控除の根拠',sel('自動',150)],['事業で使う割合',inp('登録した割合',150,'ph')],['摘要（空なら相手の名前）',inp('',170)]].map(([a,b])=>`<div><div class="lb">${a}</div>${b}</div>`).join('')}</div>
<div style="margin-top:12px"><span class="btn s">私的な支出</span></div>
<h2>この相手の、今後の取込</h2>
${[['何もしない'],['仕訳ルールを作り、候補に出す',1],['仕訳ルールを作り、自動で確定する']].map(([t,on])=>`<div class="pick ${on?'on':''}"><span class="rd ${on?'on':''}"></span>${t}</div>`).join('')}
<h2>作られる仕訳　3 件</h2>
<table style="max-width:460px"><tr><th>科目<th class="n">借方<th class="n">貸方</tr><tr><td>消耗品費<td class="n">7,000<td></tr><tr><td>普通預金<td><td class="n">7,000</tr></table>
<div class="row end" style="margin-top:16px;padding-top:14px;border-top:1px solid var(--line)"><span class="btn pri">3 件を確定する</span></div></div></div>`),

link:books('取引の仕訳',`<h1>取引の仕訳</h1>
<div class="tabs"><span>未仕訳 12</span><span>まとめて仕訳</span><span>仕訳済み</span><span class="on">未結付の利用明細 5</span></div>
<div class="split"><div class="l"><table><tr><th style="padding-left:24px">利用日<th>店名<th class="n" style="padding-right:18px">金額</tr>
${[['2026-04-09','架空ソフト','3,300',1],['2026-04-15','架空ホテル','12,000'],['2026-04-21','架空カフェ','1,764'],['2026-05-06','架空文具','4,320'],['2026-05-10','架空クラウド','10,000']].map(([d,p,a,on])=>`<tr class="${on?'on':''}"><td style="padding-left:24px">${d}<td>${p}<td class="n" style="padding-right:18px">${a}</tr>`).join('')}</table></div>
<div class="r"><div class="b" style="font-size:16px">2026-04-09　架空ソフト　3,300 円</div><div class="sub sm">デビットカードの利用明細</div>
<h2>同じ支払いの、銀行の取引を選ぶ</h2><div class="row" style="margin-bottom:10px"><span class="lb">日付</span>${inp('2026-04-02',118)}<span class="sub">〜</span>${inp('2026-04-23',118)}</div>
${[['2026-04-10','△ 3,300','未仕訳','日付の差 1 日　金額の差 0 円',1],['2026-04-11','△ 3,400','消耗品費','日付の差 2 日　金額の差 100 円']].map(([d,a,t,s,on])=>`<div class="pick ${on?'on':''}"><span class="rd ${on?'on':''}"></span><span>${d}</span><b style="width:80px;text-align:right">${a}</b><span class="tag">${t}</span><span class="grow"></span><span class="sub sm">${s}</span></div>`).join('')}
<div class="note in2" style="margin-top:14px">結び付けると、銀行の取引に店名「架空ソフト」を表示します。計上は銀行の取引の 1 回だけです。</div>
<div class="row end" style="margin-top:16px"><span class="btn">対象外にする</span><span class="btn pri">結び付ける</span></div></div></div>`,{h:470}),

journal:books('仕訳帳',`<h1>仕訳帳</h1>
<div class="row" style="margin-bottom:8px"><span class="lb">期間</span>${inp('2026-04-01',112)}<span class="sub">〜</span>${inp('2026-04-30',112)}<span class="lb">金額</span>${inp('',76)}<span class="sub">〜</span>${inp('',76)}<span class="lb">取引先</span>${sel('すべて',120)}<span class="lb">科目</span>${sel('すべて',120)}</div>
<div class="row" style="margin-bottom:10px"><span class="sm"><span class="ck on"></span> 訂正前の仕訳と反対仕訳を隠す</span><span class="grow"></span><span class="btn">CSV</span><span class="btn pri">仕訳を登録</span></div>
<table><tr><th class="n">番号<th>取引日<th>借方<th>貸方<th class="n">金額<th>摘要<th class="n">証憑</tr>
${[[12,'2026-04-10','通信費','普通預金','5,500','4 月分 通信費','1',1],[13,'2026-04-10','新聞図書費','事業主借','3,300','技術書','1'],[9,'2026-04-15','工具器具備品','普通預金','280,000','作業用 PC','1'],[14,'2026-04-25','地代家賃 ほか 1 行','普通預金','60,000','4 月分 家賃（按分 40%）','1'],[15,'2026-04-30','売掛金','売上高','110,000','A-004 開発支援','1']].map(r=>`<tr class="${r[7]?'on':''}"><td class="n">${r[0]}<td>${r[1]}<td>${r[2]}<td>${r[3]}<td class="n">${r[4]}<td>${r[5]}<td class="n">${r[6]}</tr>`).join('')}</table>
<div style="border:1px solid var(--line2);border-radius:8px;padding:16px 22px;margin-top:20px"><div class="row"><b style="font-size:16px">仕訳 12　2026-04-10</b><span class="grow"></span><span class="sub sm">入力 2026-06-20 10:20　画面で登録</span></div>
<table style="margin:8px 0 12px"><tr><td class="sub" style="width:60px">借方<td style="width:200px">通信費<td class="n" style="width:110px">5,500<td><span class="tag">課税 10%</span> <span class="tag">適格請求書</span></tr><tr><td class="sub">貸方<td>普通預金<td class="n">5,500<td></tr></table>
<div class="kv"><span>もとの取引</span><span><a>事業用口座　2026-04-10　△ 5,500</a></span><span>証憑</span><span><a>receipt.pdf</a></span><span>履歴</span><span>訂正前 <a>仕訳 8</a>　反対仕訳 <a>仕訳 11</a></span></div>
<div class="row end"><span class="btn">取り消す</span><span class="btn">訂正する</span></div></div>`,{count:10}),

settlement:books('売掛金',`<h1>売掛金の消込</h1>
<div class="row" style="gap:22px;margin-bottom:14px"><span class="b" style="font-size:16px">2026-05-29　入金 98,790 円</span><span class="sub">カクウシヨウジ</span><span class="lb">取引先</span>${sel('架空商事',150)}</div>
<table><tr><th><th>請求<th>発生日<th class="n">残高<th class="n">入金から<th class="n">源泉徴収<th class="n">手数料<th class="n">消込の後の残高</tr>
<tr class="on"><td><span class="ck on"></span><td class="b">A-003<td>2026-03-31<td class="n">110,000<td class="n">${inp('98,790',96,'num')}<td class="n">${inp('10,210',96,'num')}<td class="n">${inp('1,000',84,'num')}<td class="n b">0</tr>
<tr><td><span class="ck"></span><td>A-004<td>2026-04-30<td class="n">110,000<td class="n">${inp('0',96,'num fix')}<td class="n">${inp('0',96,'num fix')}<td class="n">${inp('0',84,'num fix')}<td class="n">110,000</tr></table>
<div class="row" style="justify-content:flex-end;gap:26px;margin:14px 10px"><span>割り当て <b>98,790</b></span><span>入金 <b>98,790</b></span><span>差額 <b>0</b> <span class="tag ok">一致</span></span></div>
<h2>作られる仕訳</h2>
<table style="width:640px"><tr><th>借方<th class="n">金額<th style="padding-left:40px">貸方<th class="n">金額</tr><tr><td>普通預金<td class="n">98,790<td style="padding-left:40px">売掛金<td class="n">110,000</tr><tr><td>事業主貸（源泉所得税）<td class="n">10,210<td><td></tr><tr><td>支払手数料<td class="n">1,000<td><td></tr><tr class="sum"><td>合計<td class="n">110,000<td><td class="n">110,000</tr></table>
<div class="row end" style="margin-top:8px"><span class="btn">やめる</span><span class="btn pri">確定する</span></div>`,{count:10,h:520}),

documents:books('証憑',`<h1>証憑</h1>
<div class="row" style="margin-bottom:14px"><span class="lb">取引日</span>${inp('2026-04-01',112)}<span class="sub">〜</span>${inp('2026-04-30',112)}<span class="lb">金額</span>${inp('',76)}<span class="sub">〜</span>${inp('',76)}<span class="lb">取引先</span>${sel('すべて',120)}<span class="grow"></span><span class="btn pri">ファイルを登録</span></div>
<div class="split"><div class="l" style="width:660px"><table><tr><th style="padding-left:24px">取引日<th>取引先<th class="n">金額<th>種類<th>受取り方<th>仕訳</tr>
${[['2026-04-10','架空通信','5,500','領収書','電子データ','<a>12</a>',1],['2026-04-10','架空書店','3,300','領収書','紙の写し','<a>13</a>'],['2026-04-15','架空ホテル','12,000','領収書','電子データ','<span class="tag wa">なし</span>'],['2026-04-15','架空電機','280,000','領収書','電子データ','<a>9</a>'],['2026-04-25','架空不動産','60,000','請求書','電子データ','<a>14</a>']].map(r=>`<tr class="${r[6]?'on':''}"><td style="padding-left:24px">${r[0]}<td>${r[1]}<td class="n">${r[2]}<td>${r[3]}<td>${r[4]}<td>${r[5]}</tr>`).join('')}</table></div>
<div class="r" style="background:var(--soft)"><div class="row" style="margin-bottom:10px"><b>receipt.pdf</b><span class="grow"></span><span class="btn s">ダウンロード</span></div>
<div class="paper"><div style="text-align:center;font-size:19px;font-weight:700;letter-spacing:.4em">領収書</div><div style="margin-top:18px">架空 太郎 様</div><div style="font-size:24px;font-weight:700;border-bottom:1px solid;margin:10px 0 12px;padding-bottom:4px">5,500 円</div><div class="sm">但し 4 月分 通信料として<br>2026 年 4 月 10 日</div><div class="sm" style="margin-top:14px">内訳　税抜 5,000 円　消費税 (10%) 500 円</div><div class="sm" style="text-align:right;margin-top:22px">架空通信株式会社<br>登録番号 T0000000000000</div></div></div></div>`,{count:10,h:500}),

assets:books('固定資産',`<div class="row" style="margin-bottom:14px"><h1 style="margin:0">固定資産</h1><span class="grow"></span></div>
<table><tr><th>名前<th>使用開始<th class="n">取得価額<th>処理<th class="n">耐用年数<th class="n">本年の償却費<th class="n">必要経費<th class="n">期末の残高</tr>
<tr><td class="b">作業用 PC<td>2026-04-15<td class="n">280,000<td>特例で全額<td class="n">—<td class="n">280,000<td class="n">280,000<td class="n">0</tr></table>
<div style="border:1px solid var(--line2);border-radius:8px;padding:18px 22px;margin-top:22px"><h2>資産を登録</h2>
<div class="grid" style="grid-template-columns:100px 230px 116px 1fr"><span class="lb">名前</span>${inp('作業机',230)}<span class="lb">科目</span>${sel('工具器具備品',200)}<span class="lb">取得日</span>${inp('2026-06-20',130)}<span class="lb">使用開始日</span>${inp('2026-07-01',130)}<span class="lb">取得価額</span>${inp('150,000',130,'num')}<span class="lb">事業で使う割合</span><span>${inp('80',64,'num')} %</span><span class="lb">数量</span>${inp('1',64,'num')}</div>
<h2>処理</h2>
<div class="pick"><span class="rd"></span><b>特例で全額を経費にする</b><span class="sub sm">青色申告だけ。今年の残りの限度額 2,720,000 円</span></div>
<div class="pick"><span class="rd"></span><b>一括償却資産</b><span class="sub sm">3 年で 3 分の 1 ずつ</span></div>
<div class="pick on"><span class="rd on"></span><b>通常の償却</b><span class="lb">方法</span>${sel('定額法',110)}<span class="lb">耐用年数</span>${inp('15',56,'num')}<span class="lb">根拠</span>${inp('事務机（主に金属製）',210)}</div>
<h2>償却の予定</h2><table style="width:560px"><tr><th>年分<th class="n">償却費<th class="n">必要経費 (80%)<th class="n">期末の残高</tr><tr><td>2026（6 か月）<td class="n">5,025<td class="n">4,020<td class="n">144,975</tr><tr><td>2027<td class="n">10,050<td class="n">8,040<td class="n">134,925</tr><tr><td>2028<td class="n">10,050<td class="n">8,040<td class="n">124,875</tr></table>
<div class="row end"><span class="btn">やめる</span><span class="btn pri">登録する</span></div></div>`),

balance:books('帳票',`<h1>帳票</h1><div class="tabs"><span class="on">貸借対照表</span><span>損益計算書</span><span>資産推移</span><span>総勘定元帳</span></div>
<div class="row" style="margin-bottom:16px"><span class="lb">日付</span>${inp('2026-06-30',124)}<span class="tag ok">貸借 一致</span></div>
<div style="display:flex;gap:40px"><table style="flex:1;align-self:flex-start"><tr><th>資産の部<th></tr>${[['普通預金','1,220,000'],['売掛金','220,000'],['工具器具備品','430,000'],['事業主貸','130,000']].map(([a,b])=>`<tr><td>${a}<td class="n"><a>${b}</a></tr>`).join('')}<tr><td>&nbsp;<td></tr><tr class="sum"><td>合計<td class="n">2,000,000</tr></table>
<table style="flex:1;align-self:flex-start"><tr><th>負債・資本の部<th></tr>${[['未払金','100,000'],['元入金','800,000'],['事業主借','100,000'],['所得（青色申告特別控除の前）','1,000,000']].map(([a,b])=>`<tr><td>${a}<td class="n"><a>${b}</a></tr>`).join('')}<tr><td>&nbsp;<td></tr><tr class="sum"><td>合計<td class="n">2,000,000</tr></table></div>
<p class="sub sm" style="margin-top:20px">金額を選ぶと、もとになった仕訳の一覧に移ります。</p>`,{h:470}),

trend:books('帳票',`<h1>帳票</h1><div class="tabs"><span>貸借対照表</span><span>損益計算書</span><span class="on">資産推移</span><span>総勘定元帳</span></div>
<div class="row" style="margin-bottom:12px"><span class="lb">期間</span>${inp('2026-01',92)}<span class="sub">〜</span>${inp('2026-06',92)}<span class="lb" style="margin-left:12px">表示</span>${sel('合計',110)}<span class="sm" style="margin-left:12px"><span class="ck"></span> 決算の仕訳を含める</span></div>
${chart(1030,280)}
<table style="margin-top:14px"><tr><th>月末<th class="n">資産<th class="n">負債<th class="n">純資産</tr>${trend.slice().reverse().map(d=>`<tr><td>${d[0]}<td class="n">${y(d[1])}<td class="n">${y(d[2])}<td class="n">${y(d[1]-d[2])}</tr>`).join('')}</table>
<p class="sub sm">資産には、事業主貸を含めません。</p>`),

closing:books('年分の決算',`<h1>2026 年分の決算</h1><div class="steps"><span>1 設定<em>済</em></span><span>2 決算の仕訳<em>済</em></span><span>3 内訳<em>済</em></span><span class="on">4 締め</span></div>
<h2>締めの前の検査</h2><table style="width:760px">${[['未仕訳の取引','0 件'],['明細の残高と帳簿の残高','一致'],['貸借','一致'],['減価償却と家事按分の仕訳','登録済み'],['利用者への確認','すべて回答済み']].map(([a,b])=>`<tr><td style="width:320px">${a}<td>${b}<td class="n"><span class="tag ok">問題なし</span></tr>`).join('')}<tr><td>証憑の無い経費<td>3 件　<a>確認する</a><td class="n"><span class="tag wa">締められる</span></tr></table>
<h2>締める内容</h2><div style="display:flex;gap:56px">${[['売上','4,800,000'],['経費','1,650,000'],['控除前の所得','3,150,000']].map(([a,b])=>`<div><div class="lb">${a}</div><div class="fig">${b}</div></div>`).join('')}</div>
<div class="row" style="margin-top:16px"><span class="btn pri">決算を締める</span><span class="sub sm">締めると、仕訳と設定を変更できなくなります。解除すれば直せます。</span></div>
<h2 style="margin-top:28px">締めた決算</h2><table><tr><th class="n" style="width:60px">版<th>締めた日<th class="n">控除前の所得<th>状態</tr><tr><td class="n">1<td>2027-02-10<td class="n">3,130,000<td><span class="tag">取り下げ</span> <span class="sub sm">2027-02-18 に締めを解除（理由: 経費の二重計上の訂正）</span></tr></table>`,{count:0}),

closing_settings:books('年分の決算',`<h1>2026 年分の決算</h1><div class="steps"><span class="on">1 設定</span><span>2 決算の仕訳</span><span>3 内訳</span><span>4 締め</span></div>
<div class="grid" style="grid-template-columns:130px 1fr;gap:12px 14px"><span class="lb">申告の種類</span><span><span class="rd on"></span> 青色　　<span class="rd"></span> 白色　　<span class="tag">前の年分から写した</span></span>
<span class="lb">消費税</span><span><span class="rd on"></span> 免税　　<span class="rd"></span> 簡易課税　　<span class="rd"></span> 本則課税　　<span class="tag">前の年分から写した</span></span>
<span class="lb">特例</span><span>${inp('使わない',150,'fix')}　<span class="sub sm">課税事業者の年だけ選べます</span></span>
<span class="lb">経理方式</span><span><span class="rd on"></span> 税込　　<span class="faint"><span class="rd"></span> 税抜</span>　　<span class="sub sm">免税の年は税込だけです</span></span>
<span class="lb">登録番号</span><span>${inp('',190)}　<span class="lb">登録日</span>　${inp('',124)}</span></div>
<h2 style="margin-top:28px">確認が要ること</h2><table>${[['青色申告の承認を受けていますか','はい','いいえ',1,''],['消費税の設定は、届出やインボイスの登録と合っていますか','はい','いいえ',0,'<span class="tag wa">未回答</span>'],['帳簿に無い課税売上げ（事務所や駐車場の賃貸など）がありますか','ない','ある',1,'']].map(([q,a,b,on,t])=>`<tr><td>${q}<td style="width:110px" class="n">${t}<td style="width:230px"><span class="rd ${on?'on':''}"></span> ${a}　　<span class="rd"></span> ${b}</tr>`).join('')}</table>
<div class="note wa" style="margin-top:16px">答えていない確認が 1 つあります。答えるまで、決算を締められません。</div>
<div class="row end" style="margin-top:16px"><span class="btn pri">設定を保存する</span></div>`,{count:0,h:560}),

invoices:books('売掛金',`<div class="row" style="margin-bottom:14px"><h1 style="margin:0">売掛金</h1><span class="grow"></span><span class="btn pri">請求を登録</span></div>
<div class="tabs"><span class="on">残高あり</span><span>すべて</span></div>
<div class="row" style="margin-bottom:10px"><span class="lb">取引先</span>${sel('すべて',150)}<span class="lb" style="margin-left:12px">残高を見る日</span>${inp('2026-05-31',124)}</div>
<table><tr><th>発生日<th>取引先<th>番号<th class="n">請求の額<th class="n">源泉徴収の見込み<th class="n">残高<th>請求書</tr>
${[['2026-03-31','A-003'],['2026-04-30','A-004']].map(([d,n])=>`<tr><td>${d}<td>架空商事<td>${n}<td class="n">110,000<td class="n">10,210<td class="n b">110,000<td><a>${n}.pdf</a></tr>`).join('')}
<tr class="sum"><td>合計<td><td><td><td><td class="n">220,000<td></tr></table>
<h2 style="margin-top:28px">請求に割り当てていない入金</h2><table><tr><td style="width:130px">2026-05-29<td>カクウシヨウジ<td class="n b">98,790<td class="n" style="width:120px"><span class="btn s pri">消し込む</span></tr></table>`,{h:480}),

import_closing:filing(0,`<div class="note wa" style="margin-bottom:18px"><b>新しい決算があります。</b>取り込むまで、申告は確定できません。申告の金額も変わりません。</div>
<table><tr><th><th class="n">取り込んだ決算　版 1<th class="n">新しい決算　版 2<th class="n">差</tr><tr><td class="sub">締めた日<td class="n">2027-02-10<td class="n">2027-02-20<td></tr>${[['売上','4,800,000','4,800,000','0'],['経費','1,670,000','1,650,000','△ 20,000'],['控除前の所得','3,130,000','3,150,000','20,000',1],['源泉徴収税額','122,520','122,520','0']].map(r=>`<tr class="${r[4]?'b':''}"><td>${r[0]}<td class="n">${r[1]}<td class="n">${r[2]}<td class="n">${r[3]}</tr>`).join('')}</table>
<div class="row end" style="margin-top:16px"><span class="btn pri">この決算を取り込む</span></div>
<h2 style="margin-top:30px">締める前の見込み</h2><div class="row"><span class="btn">試算を取り込む</span><span class="sub sm">締める前の帳簿で、税額の見込みを計算します。申告の確定には使えません。</span></div>`,{v:1,res:'<span class="tag wa">新しい決算がある</span>',h:520}),

filing_settings:filing(1,`<div class="grid" style="grid-template-columns:150px 1fr;gap:14px 14px"><span class="lb">決算の設定</span><span>青色 / 免税 / 税込　<a>決算の画面で変更</a></span>
<span class="lb">電子帳簿</span><span>${sel('届け出ていない',220)}</span></div>
<h2 style="margin-top:26px">事業以外の所得</h2><div class="sub sm" style="margin-bottom:10px">その年にあるものを選びます。選んだ種類の入力欄が、次の「申告情報」に出ます。</div>
<div style="display:grid;grid-template-columns:repeat(4,1fr);gap:10px 14px;max-width:820px">${['給与','雑（年金）','雑（業務）','雑（その他）','配当','利子','一時','不動産','総合課税の譲渡','上場株式等の譲渡','上場株式等の配当','先物取引'].map(t=>`<span><span class="ck"></span> ${t}</span>`).join('')}</div>
<div class="note in2" style="margin-top:22px">何も選んでいません。事業所得だけで申告します。</div>
<div class="row end" style="margin-top:16px"><span class="btn pri">申告情報へ</span></div>`,{h:500}),

inputs:filing(2,`<h2>対応していないものの確認</h2>
<table>${[['土地建物の譲渡、山林、退職の所得がありますか','ない','ある'],['住宅ローン控除など、配当控除のほかの税額控除を受けますか','受けない','受ける']].map(([q,a,b])=>`<tr><td>${q}<td style="width:260px"><span class="rd on"></span> ${a}　　<span class="rd"></span> ${b}</tr>`).join('')}</table>
<h2 style="margin-top:26px">所得控除</h2>
<table><tr><th style="width:210px">種類<th>支払先<th class="n" style="width:150px">支払った額<th style="width:250px">証明書</tr>
${[['社会保険料','架空市 国民健康保険','206,190','<a>kokuho.pdf</a>'],['社会保険料','国民年金','213,810','<a>nenkin.pdf</a>'],['生命保険料（新契約）','架空生命','96,000','<a>seiho.pdf</a>'],['寄附金（ふるさと納税）','架空町','30,000','<span class="btn s">ファイルを付ける</span>']].map(r=>`<tr><td>${r[0]}<td>${r[1]}<td class="n">${inp(r[2],110,'num')}<td>${r[3]}</tr>`).join('')}</table>
<div class="row" style="margin-top:12px"><span class="btn">控除を足す</span></div>
<h2 style="margin-top:26px">予定納税と、前年までの損失</h2><div class="row"><span class="lb">予定納税額</span>${inp('0',110,'num')}<span class="lb" style="margin-left:20px">繰り越した損失</span><span>なし</span><span class="btn s">登録する</span></div>
<div class="row end" style="margin-top:14px"><span class="btn pri">計算の確認へ</span></div>`),

calculation:filing(3,`<div style="display:flex;gap:28px"><div style="flex:1"><table>
${[['控除前の所得','3,150,000'],['青色申告特別控除','△ 650,000',1],['事業所得','2,500,000',0,1],['所得控除','△ 1,528,000'],['課税される所得','972,000',0,1],['所得税','48,600'],['復興特別所得税','1,020'],['源泉徴収税額','△ 122,520']].map(r=>`<tr class="${r[2]?'on':''} ${r[3]?'b':''}"><td>${r[0]}<td class="n">${r[1]}<td class="n" style="width:80px"><a>根拠</a></tr>`).join('')}</table>
<div style="display:flex;align-items:baseline;gap:20px;justify-content:flex-end;margin:16px 10px"><span class="b">還付される税金</span><span class="fig" style="font-size:30px">72,900 円</span></div>
<div class="row end"><span class="btn pri">確定と書類へ</span></div></div>
<div style="width:390px;border:1px solid var(--line2);border-radius:8px;padding:16px 20px;align-self:flex-start"><h2>根拠: 青色申告特別控除</h2>
<div class="sm" style="background:var(--soft);border-radius:6px;padding:9px 12px;margin-bottom:12px">上限額と、控除前の所得の少ない方</div>
<div class="kv sm"><span>上限額</span><span class="b">650,000</span><span>控除前の所得</span><span>3,150,000</span><span>適用期間</span><span>2020-01-01 〜 2026-12-31</span><span>出典</span><span><a>国税庁 No.2072</a></span></div>
<h2>この額の条件</h2><div class="sm">${[['済','複式簿記で記帳している'],['済','貸借対照表と損益計算書がある'],['前提','期限内に e-Tax で申告する']].map(([s,t])=>`<div style="margin:4px 0"><span class="tag ${s==='済'?'ok':'wa'}">${s}</span> ${t}</div>`).join('')}</div></div></div>`,{h:500}),

finalize:filing(4,`<div class="row" style="gap:12px;margin-bottom:20px"><span class="tag ok">決算 最新</span><span class="tag ok">確認 すべて回答</span><span class="tag ok">検算 一致</span><span class="sub sm">2027-03-01 に確定</span><span class="grow"></span><span class="btn">確定を解除</span></div>
<table><tr><th>所得税の書類<th></tr><tr><td><b>e-Tax データ (.xtx)</b>　<span class="sub sm">申告書と決算書</span><td class="n"><span class="btn pri">出力</span></tr><tr><td>青色申告決算書<td class="n"><span class="btn s">転記の一覧</span> <span class="btn s">控え (PDF)</span></tr><tr><td>確定申告書<td class="n"><span class="btn s">転記の一覧</span> <span class="btn s">控え (PDF)</span></tr></table>
<p class="sub sm">控えは手元に残すためのもので、提出には使えません。消費税は免税なので、書類はありません。</p>
<div class="note in2" style="margin-top:22px">e-Tax データにマイナンバーは入っていません。利用者識別番号と電子署名の欄も空です。</div>`,{fix:'確定済み',h:400}),
}
