// All signing keys, alternate trust and socket redirection live only in this test.
import {test, after} from 'node:test'
import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {X509Certificate,createHash,randomBytes,sign} from 'node:crypto'
import {mkdtempSync,cpSync,writeFileSync,readFileSync,rmSync} from 'node:fs'
import https from 'node:https'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {encode} from '../verifier/vendor/tee-attestation-js/src/lib/cbor.js'
import * as real from '../verifier/verify.mjs'
import * as z from '../.work/zecblock/server/lib/attestation-verifier.mjs'

const tmp=mkdtempSync(join(tmpdir(),'noir-verify-'))
after(()=>rmSync(tmp,{recursive:true,force:true}))
const file=s=>join(tmp,s)
const read=s=>readFileSync(file(s),'utf8')
const write=(s,text)=>writeFileSync(file(s),text)
const openssl=s=>execFileSync('openssl',s.split(' '),{cwd:tmp,stdio:'pipe'})
const sha=b=>createHash('sha256').update(b).digest('hex')
openssl('req -x509 -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 -sha384 -nodes -subj /CN=test-root -keyout root.key -out root.crt -days 1 -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign')
openssl('req -new -newkey ec -pkeyopt ec_paramgen_curve:secp384r1 -nodes -subj /CN=localhost -keyout leaf.key -out leaf.csr')
write('extensions','basicConstraints=critical,CA:FALSE\nsubjectAltName=DNS:localhost\nkeyUsage=digitalSignature\n')
openssl('x509 -req -in leaf.csr -CA root.crt -CAkey root.key -CAcreateserial -days 1 -sha384 -out leaf.crt -extfile extensions')
const root=new X509Certificate(read('root.crt')).raw
const leaf=new X509Certificate(read('leaf.crt')).raw
const fingerprint=sha(leaf)
const key=read('leaf.key')
const nonce=randomBytes(32)
const pcrs={0:Buffer.alloc(48,1),1:Buffer.alloc(48,2),2:Buffer.alloc(48,3)}
const b={authority:'published',referenceUrl:'https://example.invalid/',commit:'a'.repeat(40),
  pcrs:Object.fromEntries(Object.entries(pcrs).map(([k,v])=>['PCR'+k,v.toString('hex')]))}
function evidence(changes={},tls={},tamper=false){
  const header=Buffer.from('a1013822','hex')
  const payload=encode({module_id:'mock',digest:'SHA384',timestamp:Date.now(),pcrs,certificate:leaf,
    cabundle:[root],nonce,user_data:Buffer.from(JSON.stringify({tls:{domain:'localhost',
    mode:'tls',certfp:fingerprint,...tls}})),...changes})
  const sig=sign('sha384',encode(['Signature1',header,Buffer.alloc(0),payload]),{key,dsaEncoding:'ieee-p1363'})
  if(tamper) sig[0]^=1
  const document=Buffer.from(encode([header,{},payload,sig])).toString('base64')
  return {document,fingerprint}
}
// Copy only into a private temporary directory. Both verifier entry points keep
// production trust. The observer file itself must remain bit-identical.
cpSync('verifier',file('local'),{recursive:true})
cpSync('.work/zecblock/server',file('server'),{recursive:true})
for(const folder of ['local','server']){
  const path=folder+'/vendor/tee-attestation-js/src/tee/nitro.js'
  write(path,read(path).replace(/-----BEGIN CERTIFICATE-----[\s\S]*?-----END CERTIFICATE-----/,read('root.crt').trim()))
}
write('local/verify.mjs',read('local/verify.mjs').replace(/const trusted = '[a-f0-9]+'/,"const trusted = '"+sha(root)+"'"))
const local=await import(file('local/verify.mjs'))
const observer=await import(file('server/lib/attestation-verifier.mjs'))
const assess=(ev,base=b,n=nonce)=>local.assess(ev,'localhost',n,base)

test('pinned observer version, public IPv4, limits and baseline semantics',async()=>{
  assert.equal(sha(read('server/lib/attestation-verifier.mjs')),'a25a65c36faf3a7e45fda0b27ae7e2d6c89ee6a7aae7cfe3593b0f341b49b9d7')
  assert.equal(z.MAX_RESPONSE_BYTES,65536)
  assert.equal(z.DEADLINE_MS,15000)
  assert.equal((await z.observeEndpoint({hostname:'localhost'},{dialAddress:'127.0.0.1'})).errorCode,'private_address')
  assert.equal(z.checkRelease(b.pcrs,b),'published_match')
  assert.equal(z.checkRelease(b.pcrs,{...b,authority:'reproduced'}),'reproduced_match')
  assert.equal(z.checkRelease(b.pcrs,null),'unconfirmed')
  for(const url of ['http://host.test/attestation','https://host.test:123/attestation','https://host.test/attestation?x']){
    assert.throws(()=>real.endpoint(url))
  }
  write('bad.json','{}')
  await assert.rejects(real.baseline(file('bad.json')))
})

test('COSE signature, replay, wrong AWS root, timestamp, digest and malformed CBOR fail closed',async()=>{
  const ev=evidence()
  assert.equal((await real.assess(ev,'localhost',nonce,b)).reason,'invalid_certificate_chain')
  await assert.rejects(z.verifyCertificatePath(Buffer.from(ev.document,'base64')))
  assert(real.passed(await assess(ev)))
  assert(!real.passed(await assess(ev,null)))
  assert.equal((await assess(ev,null)).release,'unconfirmed')
  assert.equal((await assess(ev,b,randomBytes(32))).evidence,'failed')
  for(const bad of [evidence({}, {},true),evidence({digest:'SHA256'}),evidence({timestamp:Date.now()-301000}),
    evidence({timestamp:Date.now()+40000}),evidence({pcrs:{...pcrs,0:Buffer.alloc(48)}}),
    evidence({pcrs:{...pcrs,1:Buffer.alloc(47)}}),evidence({cabundle:[leaf]}),
    evidence({nonce:Buffer.alloc(31)}),{document:'AA=='},{document:'!'},{document:ev.document+'AA=='}]){
    assert.equal((await assess(bad)).evidence,'failed')
  }
})

test('binding and all three baseline values are independently required',async()=>{
  for(const change of [{domain:'wrong'},{mode:'tcp'},{certfp:'0'.repeat(64)}]){
    const r=await assess(evidence({},change))
    assert.equal(r.evidence,'verified')
    assert.equal(r.tlsBinding,'mismatch')
    assert(!real.passed(r))
  }
  for(const name in b.pcrs){
    const bad={...b,pcrs:{...b.pcrs,[name]:'f'.repeat(96)}}
    assert.equal((await assess(evidence(),bad)).release,'mismatch')
    assert.equal(z.checkRelease(b.pcrs,bad),'mismatch')
  }
})

test('real observeEndpoint and independent client over loopback TLS, mock signer and test root',async t=>{
  let mode='ok'
  const nonces=new Set()
  const server=https.createServer({key,cert:read('leaf.crt'),minVersion:'TLSv1.3'},async(req,res)=>{
    assert.equal(req.method,'POST')
    assert.equal(req.url,'/attestation')
    assert.equal(req.socket.alpnProtocol,false)
    let data=''
    for await (const chunk of req) data+=chunk
    const n=JSON.parse(data).nonce
    assert(!nonces.has(n))
    nonces.add(n)
    if(mode==='redirect') return res.writeHead(302,{Location:'/'}).end()
    if(mode==='limit') return res.end(' '.repeat(65537))
    const ev=evidence({nonce:Buffer.from(n,'base64')})
    res.writeHead(200,{'Content-Type':'application/json'}).end(JSON.stringify({document:ev.document}))
  })
  await new Promise(ok=>server.listen(0,'127.0.0.1',ok))
  t.after(()=>server.close())
  const orig=https.request
  t.mock.method(https,'request',(opts,cb)=>{
    assert.equal(opts.rejectUnauthorized,true)
    assert.equal(opts.port,443)
    return orig({...opts,hostname:'127.0.0.1',servername:'localhost',port:server.address().port,
      ca:read('root.crt'),lookup:undefined},cb)
  })
  const endpoint={hostname:'localhost',baseline:b}
  assert.equal((await z.observeEndpoint(endpoint)).errorCode,'invalid_certificate_chain')
  const r=await observer.observeEndpoint(endpoint)
  assert.equal(r.evidence,'verified',r.errorCode)
  assert.equal(r.tlsBinding,'matched')
  assert.equal(r.release,'published_match')
  assert.equal(r.certificateFingerprint,fingerprint)
  assert(real.passed(await local.observe('localhost',b)))
  assert(real.passed(await local.observe('localhost',b)))
  assert.equal(nonces.size,4)
  const {trial}=await import(file('local/trial.mjs'))
  const report=await trial('localhost',b.pcrs,observer.observeEndpoint)
  assert(report.trialPassed && report.replayRejected && report.zecblock.candidatePcrMatch)
  assert.equal(report.release,'unconfirmed')
  const mismatch=await trial('localhost',{...b.pcrs,PCR1:'f'.repeat(96)},observer.observeEndpoint)
  assert(!mismatch.trialPassed)
  assert.equal(nonces.size,10)
  mode='redirect'
  await assert.rejects(local.observe('localhost',b),/http_302/)
  mode='limit'
  await assert.rejects(local.observe('localhost',b),/response_too_large/)
})
