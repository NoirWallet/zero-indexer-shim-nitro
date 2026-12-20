// Run only via scripts/accept.sh against an authorized isolated endpoint.
import {randomBytes} from 'node:crypto'
import assert from 'node:assert/strict'
import {endpoint,baseline,request,assess,passed} from '../verifier/verify.mjs'
const domain=endpoint(process.argv[2])
assert.notEqual(domain,'tee.zknoir.com')
const b=await baseline(process.argv[3])
const first=randomBytes(32),second=randomBytes(32)
const a=await request(domain,first)
const c=await request(domain,second)
for(const [packet,nonce] of [[a,first],[c,second]]){
  const result=await assess(packet,domain,nonce,b)
  assert(passed(result),result.reason)
}
assert.equal((await assess(a,domain,second,b)).reason,'invalid_signature_or_nonce')
for(const key of ['PCR0','PCR1','PCR2']){
  const altered={...b,pcrs:{...b.pcrs,[key]:'f'.repeat(96)}}
  assert.equal((await assess(a,domain,first,altered)).release,'mismatch')
}
console.log('Two fresh documents verified. Replay and three mismatched baselines rejected.')
