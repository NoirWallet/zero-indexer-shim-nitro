import {execFileSync} from 'node:child_process'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {observeEndpoint} from '../.work/zecblock/server/lib/attestation-verifier.mjs'
import {trial} from '../verifier/trial.mjs'

const root=new URL('../out/production-candidate/',import.meta.url)
const read=f=>readFileSync(new URL(f,root))
const digest='96abdd1e9d7cebc73abb3c6799118bfec363b8b057b53126354c132af58594e1'
const check=JSON.parse(read('comparison.json'))
if(!check.identicalBytes || check.sha256!==digest) throw Error('wrong_candidate')
for(const id of ['a','b']){
  const d=JSON.parse(read(id+'/describe.json'))
  if(!d.CheckCRC || createHash('sha256').update(read(id+'/candidate.eif')).digest('hex')!==digest ||
    !['PCR0','PCR1','PCR2'].every(k=>/^[0-9a-f]{96}$/.test(check.pcrs[k]) &&
      check.pcrs[k]!=='0'.repeat(96) && d.Measurements[k]===check.pcrs[k])) throw Error('invalid_build_record')
}
if(!execFileSync('openssl',['version'],{encoding:'utf8'}).startsWith('OpenSSL 3.')) throw Error('openssl3_required')
if(process.argv[2]==='--trial-preflight'){
  console.log('LOCAL_CHECK_OK')
}else if(process.argv[2]==='--trial'){
  try {
    const r=await trial('tee.zknoir.com',check.pcrs,observeEndpoint)
    console.log(JSON.stringify(r,null,2))
    if(!r.trialPassed) process.exitCode=1
  } catch(e) {
    console.log(JSON.stringify({trialPassed:false,release:'unconfirmed',reason:e.code||'request_failed'}))
    process.exitCode=1
  }
}else throw Error('explicit_trial_mode_required')
