from pathlib import Path
import subprocess

import sys

source = Path(sys.argv[1] if len(sys.argv) > 1 else "domus-3/index.html").read_text()
entries = [
    ("function canAnalyzeArchivedUdoc(", "function renderDocuments("),
    ("async function udocArchivedDocument(", "async function udocVerifyWriter("),
    ("async function udocClaimReading(", "function udocPendingKey("),
    ("const udocMoney=", "function udocReviewIsCurrent("),
    ("function udocStoredResult(", "async function udocClaimReading("),
    ("async function saveUdocReview(", "const udocReviewUrl=("),
    ("async function readUdocSelection(", "udocReviewButton.addEventListener"),
    ("async function openStoredUdocReview(", "document.getElementById('udocReviewDialog').addEventListener"),
]
functions = "\n".join(source[source.index(start): source.index(end, source.index(start))]
                      for start, end in entries)
prefix = """
const udocReviewUrl='/v1/documents/review', udocReviewButton={disabled:false};
let udocArchiveOpening=false, udocReviewSession, selectedDocumentFiles=[], calls=0, copies=0, failRaw=false;
let udocReviewSaving=false, economicDrafts=[];
const user={id:'account'}, household={id:'home'};
const normDocText=value=>value.toLowerCase();
const personFromDocumentText=value=>({'Persona Titular':'owner','Persona Pagadora':'payer'})[value]??null;
const original=new Blob(['factura archivada'],{type:'application/pdf'});
const doc={id:'invoice',household_id:'home',file_retained:true,storage_path:'home/invoice.pdf',
  document_type:'invoice',file_name:'invoice.pdf',updated_at:'2026-11-28T11:00:00Z'};
const documents=[doc];
const getDocumentBlob=async()=>{copies++;return original;};
const selectDocumentFiles=selection=>{selectedDocumentFiles=selection.files;};
const sb={auth:{getSession:async()=>({data:{session:{user,access_token:'synthetic-token'}}})},
 from:table=>{if(table!=='documents')throw Error('unexpected economic write');return {select:()=>({eq(key,value){
   if(key==='id'&&value!==doc.id||key==='household_id'&&value!==doc.household_id)throw Error('wrong archive scope');
   return this;
 },maybeSingle:async()=>({data:{...doc}})}),
 update(payload){return {eq(){return this;},async select(){
   doc.updated_at=new Date(Date.parse(doc.updated_at)+1000).toISOString();
   Object.assign(doc,payload);
   return {data:[{id:doc.id,updated_at:doc.updated_at}]};
 }}}};}};
const udocRequireCurrentReview=session=>{if(session!==udocReviewSession)throw Error('stale session');};
const udocPendingResult=()=>null,udocKeepPending=()=>true,udocClearPending=()=>{};
const udocVerifyWriter=async()=>{};
const udocReviewIsCurrent=s=>s===udocReviewSession;
const udocCloseStaleReview=()=>{throw Error('stale review');};
const refreshAll=async()=>{},renderDocDrafts=drafts=>{economicDrafts=drafts;};
const udocRetainRaw=async (d,s,result)=>{
 if(failRaw)throw Error('write not confirmed');
 doc.extracted_data={source_sha256:s.digest,udoc_raw_result:result};
 return doc;
};
const udocEnsureOriginal=()=>{throw Error('attempted to upload the archived original');};
window.fetch=async (url,options)=>{
 calls++;
 if(url!==udocReviewUrl||options.headers.Authorization!=='Bearer synthetic-token')throw Error('wrong request');
 if(await options.body.text()!==await original.text())throw Error('wrong bytes');
 return {ok:true,json:async()=>({schema_version:'1.0',automatic_economic_action:false,
  source_sha256:udocReviewSession.digest,attempts:[{interpretation:{document_type:'invoice',
  fields:[{path:'reference.document',value:'F-12'},{path:'document.kind',value:'Factura'},{path:'party.issuer.name',value:'Proveedor de prueba'},
          {path:'date.issue',value:'2026-11-27'},{path:'total.payable',value:'12,89'}]}}]})};
};
"""
checks = """
const assert=(condition,message)=>{if(!condition)throw Error(message);};
(async()=>{
 const fields={'document.kind':'Factura','reference.document':'F-12','party.issuer.name':'Proveedor',
  'party.recipient.name':'Persona Titular','party.payer.name':'Persona Pagadora',
  'movement.type':'expense','payment.status':'Pagado','date.issue':'2026-11-27','total.payable':'12.89'};
 const paid=udocDraftFromReview({},fields);
 assert(paid.status==='done'&&paid.person_id==='owner'&&paid.payer_person_id==='payer','roles and explicit payment are distinct');
 const unknown=udocDraftFromReview({},{...fields,'payment.status':null,'party.payer.name':null});
 assert(unknown.status===null&&unknown.payer_person_id===null,'unknown payment and payer remain open');
 const local={invoice_number:'F-12',amount:12.89,type:'expense',status:'done',person_id:'owner',
  payer_person_id:'payer',expense_scope:'business'};
 const first=udocReviewDraftState([local],[unknown],'hash','first');
 const second=udocReviewDraftState(first.prepared,[unknown],'hash','second');
 assert(second.prepared[0].status==='done'&&second.prepared[0].payer_person_id==='payer'&&
  second.prepared[0].expense_scope==='business','paid state, payer and scope survive re-review');
 assert(canAnalyzeArchivedUdoc(doc),'archived invoice is eligible');
 assert(!canAnalyzeArchivedUdoc({...doc,series_id:'linked'}),'confirmed movement is ineligible');
 await openStoredUdocReview(doc.id,true);
 const dialog=document.getElementById('udocReviewDialog');
 assert(calls===1&&dialog.open,'one request opens the review');
 const input=dialog.querySelector('input');
 assert(input.value==='F-12'&&!input.readOnly,'extracted number is editable');
 dialog.close();
 await openStoredUdocReview(doc.id);
 assert(calls===1&&copies===2&&dialog.open,'stored proposal reopens without another request');
 dialog.close();
 doc.extracted_data={source_sha256:'a'.repeat(64)};
 await openStoredUdocReview(doc.id,true);
 assert(calls===1&&!dialog.open,'digest mismatch stops the request');
 doc.extracted_data={};
 failRaw=true;
 await openStoredUdocReview(doc.id,true);
 assert(calls===2&&dialog.open,'legacy invoice stays reviewable after unconfirmed raw write');
 const reopened=await udocArchivedDocument(udocReviewSession.file,udocReviewSession);
 assert(reopened.extracted_data.source_sha256===udocReviewSession.digest,
   'legacy invoice can still be resolved for explicit save');
 dialog.querySelector('input').value='F-12-CORREGIDA';
 await saveUdocReview();
 assert(!dialog.open&&doc.analysis_status==='review','explicit save leaves the document in review');
 assert(economicDrafts.length===1&&economicDrafts[0].invoice_number==='F-12-CORREGIDA'&&
   economicDrafts[0].amount===12.89,'saved draft uses reviewed fields');
 await openStoredUdocReview(doc.id);
 assert(calls===2&&dialog.querySelector('input').value==='F-12-CORREGIDA',
   'saved corrections reopen without another AI call');
 document.body.dataset.result='PASS';
})().catch(e=>{document.body.dataset.result=e.message;});
"""
shim = """
const {File}=require('node:buffer');
const crypto=require('node:crypto').webcrypto,window=globalThis;
function element(tagName){
 return {tagName,dataset:{},children:[],open:false,
  replaceChildren(){this.children=[];},append(...nodes){this.children.push(...nodes);},
  showModal(){this.open=true;},close(){this.open=false;},scrollIntoView(){},
  querySelector(tag){for(const child of this.children){if(child.tagName===tag)return child;
   const match=child.querySelector(tag);if(match)return match;}return null;}};
}
const fields=element('div'),dialog=element('dialog'),status=element('div');
dialog.append(fields);
const elems={udocReviewFields:fields,udocReviewDialog:dialog,
 udocReviewStatus:status,udocReviewSaveBtn:element('button')};
function descendants(node){return node.children.flatMap(child=>[child,...descendants(child)]);}
const document={body:element('body'),createElement:element,getElementById:id=>elems[id],
 querySelectorAll(selector){const index=Number(selector.split('"')[1]);return descendants(fields)
  .filter(node=>node.tagName==='input'&&node.dataset.udocAttempt===index);}};
process.on('beforeExit',()=>{
 if(document.body.dataset.result!=='PASS')throw Error(document.body.dataset.result||status.textContent);
 console.log('UDOC: lectura archivada, huella, fallo de guardado inicial, revisión guardada y reapertura sin repetir IA.');
});
"""
subprocess.run(["node", "--unhandled-rejections=strict", "-"],
               input=shim+prefix+functions+checks, text=True, check=True)
