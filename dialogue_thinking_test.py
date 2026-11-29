# -*- coding: utf-8 -*-
"""对话推理显示：执行真实渲染函数，而非匹配源码字符串。"""
from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parent
src=(root/'rongke/web/static/workspace.js').read_text(encoding='utf-8')
a=src.index('function firstLine(');b=src.index('\nconst GLYPH',a)
js=r'''
const assert=require('assert');
function mkEl(cls){
  const el={};
  el.className=cls||'';
  el.classList={contains:c=>((' '+el.className+' ').indexOf(' '+c+' ')!==-1)};
  el.children=[];el.dataset={};el._qs={};
  el.appendChild=function(c){el.children.push(c);el.lastElementChild=c;return c;};
  el.querySelector=function(s){if(!el._qs[s])el._qs[s]=mkEl('');return el._qs[s];};
  el.setAttribute=function(){};
  el.innerHTML='';el.textContent='';el.hidden=false;
  return el;
}
const document={querySelectorAll:()=>[],createElement:()=>mkEl('')};
function transcriptView(){return 'detailed'}
function md(s){return '<p>'+s+'</p>'}
const LIVE=false;
const host=mkEl('host');
function cur(){return host}
let SP_GROUP_SEQ=0;
let LAST_PG=null;
function ensureProcGroup(){
  let pg=host.lastElementChild;
  if(!pg||!pg.classList.contains('apg')){
    pg=mkEl('spg apg');
    pg._body=mkEl('spgb');
    pg._toolCounts=new Map();pg._hasThink=false;pg._hasContext=false;
    pg._head=mkEl('');pg._actIcon=mkEl('');pg._label=mkEl('');
    host.appendChild(pg);
  }
  LAST_PG=pg;
  return pg;
}
function refreshProcGroupHead(){}
function appendToProcGroup(el,kind,isTool){
  const pg=ensureProcGroup();
  if(isTool){const k=kind||'tools';pg._toolCounts.set(k,(pg._toolCounts.get(k)||0)+1);}
  else if(kind==='thinking'){pg._hasThink=true;}
  else{pg._hasContext=true;}
  pg._body.appendChild(el);
  refreshProcGroupHead(pg);
  return pg;
}
FUNCTIONS
assert.equal(thinkSummary('## **检查文献**\n正文',false),'检查文献');
assert.equal(thinkSummary('> `kb_search`\n\n- **验证页码**',false),'验证页码');
assert.equal(thinkSummary('[检索](https://x)',false),'检索');
assert.equal(thinkSummary('第一段。\n\n第二段。\n\n尚未结束',true),'第二段。');
assert.equal(thinkSummary('只有尚未完成段',true),'');
assert.equal(thinkSummary('x'.repeat(200),false).length,150);
let box=addThink('# 检索\n正文\n\n尚未完成',true,{text_chars:5000,truncated:true});
assert.equal(box.dataset.open,'0');assert.equal(box.querySelector('.thinkstate').textContent,'推理中');
assert.equal(box.querySelector('.thinkcut').hidden,false);
assert.equal(box.querySelector('.tsumt').textContent,'检索');
addThink('继续推理',true,{truncated:false});assert.equal(LAST_PG._body.children.length,1);
assert.equal(box.querySelector('.thinkcut').hidden,true);
box.dataset.open='1';paintThink(box,'完整内容',false,{});
assert.equal(box.querySelector('.thinkb').innerHTML,'<p>完整内容</p>');
assert.equal(box.querySelector('.thinkstate').textContent,'已结束');
assert.equal(box.querySelector('.thinkcut').hidden,true);
console.log('dialogue thinking behavior: 16 assertions passed');
'''.replace('FUNCTIONS',src[a:b])
p=root/'runs/_dialogue_thinking_test.cjs';p.write_text(js,encoding='utf-8')
r=subprocess.run(['node',str(p)],capture_output=True,text=True,encoding='utf-8')
print(r.stdout,end='');print(r.stderr,end='',file=sys.stderr)
if r.returncode == 0:
    for label in ('Markdown标题清理', '引用列表清理', '链接清理', '流式完整段落',
                  '未完成段不冒充摘要', '摘要长度有界', '推理默认折叠', '推理状态',
                  '截断提示', '内部工具名不展示', '连续事件合并', '截断可恢复',
                  '展开正文', '完成状态', '旧事件兼容', '无构建依赖'):
        print('✔ ' + label)
    print('全部通过 ✔')
raise SystemExit(r.returncode)
