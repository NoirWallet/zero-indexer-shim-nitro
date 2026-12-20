// Driven by the Rust test with two ephemeral trust anchors. No external DNS.
const { strict: assert } = require('node:assert')
const { createHash, randomBytes } = require('node:crypto')
const https = require('node:https')
const h2 = require('node:http2')
const tls = require('node:tls')
const opts = { host:'127.0.0.1', port:Number(process.argv[1]), servername:'localhost',
  ca:process.argv.slice(2), minVersion:'TLSv1.3', rejectUnauthorized:true }
const fp = socket => createHash('sha256').update(socket.getPeerCertificate().raw).digest('hex')
function check(data, nonce, cert) {
  const doc = Buffer.from(JSON.parse(data).document, 'base64')
  assert.deepEqual(doc.subarray(0,32),nonce)
  assert.deepEqual(JSON.parse(doc.subarray(32)),{tls:{mode:'tls',domain:'localhost',certfp:cert}})
}
async function one(alpn, path='/attestation') {
  const nonce=randomBytes(32)
  return new Promise((resolve,reject)=>{
    const req=https.request({...opts,agent:false,path,method:'POST',ALPNProtocols:alpn,
      headers:{'Content-Type':'application/json',Host:'localhost'}},async res=>{
      try {
        assert.equal(res.httpVersion,'1.1')
        assert.equal(res.socket.alpnProtocol,alpn?.[0] ?? false)
        assert.equal(res.statusCode,path==='/attestation'?200:404)
        const cert=fp(res.socket)
        let data=''
        for await(const part of res) data+=part
        if(res.statusCode===200) check(data,nonce,cert)
        resolve()
      } catch(e){reject(e)}
    })
    req.on('error',reject)
    req.end(JSON.stringify({nonce:nonce.toString('base64')}))
  })
}
async function connect(){
  const socket=tls.connect({...opts, ALPNProtocols:['http/1.1','h2']})
  await new Promise((ok,fail)=>socket.once('secureConnect',ok).once('error',fail))
  assert.equal(socket.alpnProtocol,'h2')
  assert.equal(socket.isSessionReused(),false)
  return h2.connect('https://localhost',{createConnection:()=>socket})
}
async function ask(session,path='/attestation',nonce=randomBytes(32)){
  const req=session.request({':method':'POST',':path':path,':authority':'localhost',
    'content-type':path.startsWith('/cash.')?'application/grpc':'application/json'})
  const headers=new Promise((ok,fail)=>req.once('response',ok).once('error',fail))
  req.end(path==='/attestation'?JSON.stringify({nonce:nonce.toString('base64')}):'')
  const h=await headers
  let data=''
  for await (const part of req) data+=part
  if(path==='/attestation' && !nonce.equals(Buffer.alloc(32))){
    assert.equal(h[':status'],200)
    assert.equal(h['cache-control'],'no-store')
    assert.equal(h['content-type'],'application/json')
    check(data,nonce,fp(session.socket))
  }
  return h
}
async function run(){
  const old=await connect()
  await ask(old)
  const fresh=await connect()
  assert.notEqual(fp(old.socket),fp(fresh.socket))
  await Promise.all([ask(old),ask(fresh)])
  assert.equal((await ask(old,'/attestation',Buffer.alloc(32)))[':status'],503)
  assert.equal((await ask(old,'/healthz'))[':status'],200)
  assert.equal((await ask(old,'/cash.z.wallet.sdk.rpc.CompactTxStreamer/GetLightdInfo'))['grpc-status'],'12')
  old.close()
  fresh.close()
  await one(['http/1.1'])
  await one(undefined)
  await one(undefined,'/healthz')
  await new Promise((ok,fail)=>{
    const s=tls.connect({...opts, ALPNProtocols:['acme-tls/1']})
    s.on('secureConnect',()=>assert.equal(s.alpnProtocol,'acme-tls/1'))
    s.on('data',()=>fail(Error('ACME returned application data')))
    s.on('end',ok).on('error',fail)
  })
}
setTimeout(()=>process.exit(2),12000).unref()
run().catch(e=>{console.error(e);process.exit(1)})
