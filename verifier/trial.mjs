// A temporary, operator-pinned comparison. Public release trust is not assigned here.
import {randomBytes} from 'node:crypto'
import {assess,request} from './verify.mjs'

export async function trial(host,pcrs,observeEndpoint) {
  const match = r => r.evidence==='verified' && r.tlsBinding==='matched' &&
    ['PCR0','PCR1','PCR2'].every(k=>r.pcrs?.[k]===pcrs[k])
  const summary = r => ({evidence:r.evidence,tlsBinding:r.tlsBinding,candidatePcrMatch:match(r),
    reason:r.reason==='baseline_missing'?null:(r.reason??r.errorCode??null)})
  const a=randomBytes(32), b=randomBytes(32)
  const first=await request(host,a)
  const one=await assess(first,host,a,null)
  const second=await request(host,b)
  const two=await assess(second,host,b,null)
  const replay=await assess(first,host,b,null)
  const monitor=await observeEndpoint({hostname:host})
  const rejected=replay.reason==='invalid_signature_or_nonce'
  return {trialPassed:match(one)&&match(two)&&rejected&&match(monitor)&&monitor.errorCode===null,
    release:'unconfirmed',replayRejected:rejected,first:summary(one),second:summary(two),
    zecblock:summary(monitor)}
}
