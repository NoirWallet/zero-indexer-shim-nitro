import https from 'node:https'
import {createHash, randomBytes, X509Certificate} from 'node:crypto'
import {mkdtemp, writeFile, rm, readFile} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {execFile} from 'node:child_process'
import {promisify} from 'node:util'
import {isIP} from 'node:net'
import {parse, verify, ROOT_CERT} from './vendor/tee-attestation-js/src/tee/nitro.js'

const names = ['PCR0','PCR1','PCR2']
const max = 65536
const trusted = '641a0321a3e244efe456463195d606317ed7cdcc3c1756e09893f3c68f79bb5b'
const hex = (value, n) => typeof value === 'string' && value.length === n && /^[a-f0-9]+$/.test(value)
const fail = code => { throw new Error(code) }
const validPCRs = p => names.every(k => hex(p?.[k],96) && p[k] !== '0'.repeat(96))
const bytes = b => b instanceof Uint8Array
const canonical = b => bytes(b) && b.length > 0 && b.length <= 1024
const sha = b => createHash('sha256').update(b).digest('hex')

export function endpoint(value) {
  const u = new URL(value)
  if (u.protocol !== 'https:' || u.port || isIP(u.hostname) || !u.hostname.includes('.')
      || value !== 'https://'+u.hostname+'/attestation') fail('invalid_url')
  return u.hostname
}

export async function baseline(path) {
  if (!path) return null
  const b = JSON.parse(await readFile(path,'utf8'))
  if (!validPCRs(b.pcrs) || !hex(b.commit,40) || typeof b.sourceUrl !== 'string'
      || new URL(b.sourceUrl).protocol !== 'https:') fail('invalid_baseline')
  return b
}

export function request(hostname,nonce) {
  return new Promise((resolve,reject)=>{
    const req = https.request({hostname,port:443,path:'/attestation',method:'POST',
      agent:false,servername:hostname,rejectUnauthorized:true,minVersion:'TLSv1.3',
      headers:{'Content-Type':'application/json',Accept:'application/json'}}, res=>{
      res.on('error',reject)
      if (res.statusCode !== 200) return res.destroy(new Error('http_'+res.statusCode))
      const raw = res.socket.getPeerCertificate().raw
      if (!res.socket.authorized || !raw) return res.destroy(new Error('invalid_tls'))
      const fingerprint = sha(raw)
      const chunks=[]
      let size=0
      res.on('data',c=>{
        size+=c.length
        if(size>max) res.destroy(new Error('response_too_large'))
        else chunks.push(c)
      })
      res.on('end',()=>{
        try {
          const body=JSON.parse(new TextDecoder('utf8',{fatal:true}).decode(Buffer.concat(chunks)))
          resolve({document:body.document,fingerprint})
        } catch {reject(new Error('invalid_response'))}
      })
    })
    const timer=setTimeout(()=>req.destroy(new Error('timeout')),15000)
    req.on('close',()=>clearTimeout(timer))
    req.on('error',reject)
    req.end(JSON.stringify({nonce:nonce.toString('base64')}))
  })
}

async function pathCheck(parsed) {
  const root=new X509Certificate(ROOT_CERT)
  if(sha(root.raw)!==trusted) fail('root_pin')
  const chain=parsed.cabundle
  if (!Array.isArray(chain) || !chain.length || chain.length>8 || !chain.every(canonical)
      || !canonical(parsed.payload.certificate)) fail('certificate_format')
  const directory=await mkdtemp(join(tmpdir(),'noir-chain-'))
  try {
    const leaf=new X509Certificate(parsed.payload.certificate)
    if(leaf.ca || !leaf.raw.equals(parsed.payload.certificate)) fail('invalid_leaf')
    const pem=chain.map(der=>{
      const cert=new X509Certificate(der)
      if (!cert.ca || !cert.raw.equals(der)) fail('invalid_ca')
      return cert.toString()
    })
    await Promise.all([ROOT_CERT,pem.join('\n'),leaf.toString()].map((s,i)=>
      writeFile(join(directory,String(i)),s,{mode:0o600})))
    await promisify(execFile)('openssl',['verify','-no-CAfile','-no-CApath','-no-CAstore',
      '-trusted','0','-untrusted','1','2'],{cwd:directory,timeout:5000,maxBuffer:8192})
  } catch(e) {fail(e.code==='ENOENT'?'openssl_unavailable':'invalid_certificate_chain')}
  finally {await rm(directory,{recursive:true,force:true})}
}

export async function assess({document,fingerprint},hostname,nonce,b) {
  const report={evidence:'failed',tlsBinding:'not_checked',release:'unconfirmed',reason:null}
  try {
    if (typeof document!=='string' || !document || document.length>max) fail('invalid_document')
    const raw=Buffer.from(document,'base64')
    if (raw.toString('base64')!==document) fail('invalid_base64')
    let parsed
    try {parsed=parse(raw)} catch {fail('invalid_cose')}
    const p=parsed.payload
    if(typeof p.module_id!=='string' || !p.module_id || parsed.signature.length!==96
      || !bytes(p.nonce) || p.nonce.length!==32 || !bytes(nonce) || nonce.length!==32
      || !canonical(p.user_data) || (p.public_key!=null && (!bytes(p.public_key)||p.public_key.length>1024))
      || !p.pcrs || Object.getPrototypeOf(p.pcrs)!==Object.prototype
      || !Object.entries(p.pcrs).every(([k,v])=>/^(?:[0-9]|[12][0-9]|3[01])$/.test(k)
        && bytes(v) && v.length===48)) fail('invalid_payload')
    await pathCheck(parsed)
    const result=await verify(raw,{nonce})
    if (!result.verified) fail('invalid_signature_or_nonce')
    const now=Date.now()
    if(!Number.isSafeInteger(p.timestamp) || p.timestamp<now-300000 || p.timestamp>now+30000)
      fail('invalid_timestamp')
    if(p.digest!=='SHA384' || !validPCRs(result.pcrs)) fail('invalid_measurements')
    report.evidence='verified'
    report.pcrs=Object.fromEntries(names.map(k=>[k,result.pcrs[k]]))
    const tls=result.userData?.tls
    report.tlsBinding=tls?.mode==='tls' && tls.domain===hostname && hex(tls.certfp,64)
      && tls.certfp===fingerprint?'matched':'mismatch'
    if(b) report.release=names.every(k=>b.pcrs[k]===result.pcrs[k])?'published_match':'mismatch'
    if(report.tlsBinding!=='matched') report.reason='tls_binding_mismatch'
    else if(!b) report.reason='baseline_missing'
    else if(report.release==='mismatch') report.reason='pcr_mismatch'
  } catch(e) { report.reason=e.message }
  return report
}

export function passed(r) {
  return r.evidence==='verified' && r.tlsBinding==='matched' && r.release==='published_match' && !r.reason
}

export async function observe(host,b) {
  const nonce=randomBytes(32)
  return assess(await request(host,nonce),host,nonce,b)
}
