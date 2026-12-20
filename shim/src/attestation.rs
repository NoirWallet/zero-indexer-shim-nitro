//! Native Nitro endpoint. Binding is constructed only by the TLS acceptor.
use base64::{engine::general_purpose::STANDARD, Engine};
use http::{header, Request, Response, Version};
use http_body_util::{BodyExt, Full, Limited};
use hyper::{body::Incoming, server::conn::http1, service::service_fn};
use hyper_util::rt::{TokioIo, TokioTimer};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::{convert::Infallible, sync::Arc, time::Duration};
use tokio::{sync::Semaphore, time::timeout};
use tonic::body::Body;

const BODY_LIMIT: usize = 1024;
const DEADLINE: Duration = Duration::from_secs(3);

#[derive(Clone)]
pub(crate) struct Binding {
    domain: Arc<str>,
    data: Arc<[u8]>,
    #[cfg(test)]
    pub(crate) mock: Option<fn([u8; 32], &[u8]) -> Option<Vec<u8>>>,
}

impl Binding {
    pub(crate) fn new(domain: &str, leaf: &[u8]) -> Self {
        #[derive(serde::Serialize)]
        struct Tls<'a> {
            mode: &'a str,
            domain: &'a str,
            certfp: String,
        }
        #[derive(serde::Serialize)]
        struct UserData<'a> {
            tls: Tls<'a>,
        }
        let tls = Tls {
            mode: "tls",
            domain,
            certfp: format!("{:x}", Sha256::digest(leaf)),
        };
        Self {
            domain: domain.into(),
            data: serde_json::to_vec(&UserData { tls })
                .expect("serialize strings")
                .into(),
            #[cfg(test)]
            mock: None,
        }
    }

    fn sign(&self, nonce: [u8; 32]) -> Option<Vec<u8>> {
        #[cfg(test)]
        if let Some(mock) = self.mock {
            return mock(nonce, &self.data);
        }
        #[cfg(target_os = "linux")]
        {
            use aws_nitro_enclaves_nsm_api::{api, driver};
            let request = api::Request::Attestation {
                user_data: Some(self.data.to_vec().into()),
                nonce: Some(nonce.to_vec().into()),
                public_key: None,
            };
            let fd = driver::nsm_init();
            if fd < 0 {
                return None;
            }
            let response = driver::nsm_process_request(fd, request);
            driver::nsm_exit(fd);
            if let api::Response::Attestation { document } = response {
                return Some(document);
            }
        }
        #[cfg(not(target_os = "linux"))]
        let _ = nonce;
        None
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Challenge {
    nonce: String,
}

fn challenge(data: &[u8]) -> Option<[u8; 32]> {
    if data.iter().find(|b| !b.is_ascii_whitespace()) != Some(&b'{') {
        return None;
    }
    let req: Challenge = serde_json::from_slice(data).ok()?;
    STANDARD.decode(req.nonce).ok()?.try_into().ok()
}

fn reply(status: u16, body: String) -> Response<Body> {
    let mut response = Response::builder()
        .status(status)
        .header(header::CACHE_CONTROL, "no-store")
        .header(header::CONTENT_TYPE, "application/json");
    if status == 405 {
        response = response.header(header::ALLOW, "POST");
    }
    response
        .body(Body::new(Full::new(bytes::Bytes::from(body))))
        .unwrap()
}

fn error(status: u16) -> Response<Body> {
    if status == 503 {
        tracing::warn!("attestation unavailable");
    }
    reply(status, format!(r#"{{"error":{status}}}"#))
}

fn target<B>(req: &Request<B>, domain: &str) -> bool {
    let matches = |v: &str| {
        v.eq_ignore_ascii_case(domain)
            || v.strip_suffix(":443")
                .is_some_and(|s| s.eq_ignore_ascii_case(domain))
    };
    let mut hosts = req.headers().get_all(header::HOST).iter();
    let host = hosts.next();
    if hosts.next().is_some() || host.is_some_and(|v| !v.to_str().is_ok_and(matches)) {
        return false;
    }
    match req.version() {
        Version::HTTP_2 => {
            req.uri().scheme_str() == Some("https")
                && req.uri().authority().is_some_and(|a| matches(a.as_str()))
        }
        Version::HTTP_11 => host.is_some() && req.uri().authority().is_none(),
        _ => false,
    }
}

pub(crate) async fn handle<B>(
    req: Request<B>,
    binding: Binding,
    slots: Arc<Semaphore>,
) -> Response<Body>
where
    B: http_body::Body<Data = bytes::Bytes> + Unpin,
    B::Error: Into<crate::BoxError>,
{
    if req.uri().path_and_query().map(|p| p.as_str()) != Some("/attestation") {
        return error(404);
    }
    if req.method() != http::Method::POST {
        return error(405);
    }
    if !target(&req, &binding.domain) {
        return error(400);
    }
    let mut types = req.headers().get_all(header::CONTENT_TYPE).iter();
    if !types.next().and_then(|v| v.to_str().ok()).is_some_and(|v| {
        v.eq_ignore_ascii_case("application/json")
            || v.eq_ignore_ascii_case("application/json; charset=utf-8")
    }) || types.next().is_some()
        || req.headers().contains_key(header::CONTENT_ENCODING)
    {
        return error(415);
    }
    if binding.data.len() > 1024 {
        return error(503);
    }
    let Ok(permit) = slots.try_acquire_owned() else {
        return error(429);
    };
    let body = match timeout(
        DEADLINE,
        Limited::new(req.into_body(), BODY_LIMIT).collect(),
    )
    .await
    {
        Ok(Ok(body)) if body.trailers().is_none() => body.to_bytes(),
        Ok(Err(e)) if e.is::<http_body_util::LengthLimitError>() => return error(413),
        _ => return error(400),
    };
    let Some(nonce) = challenge(&body) else {
        return error(400);
    };
    // Cancellation of the HTTP future cannot release an outstanding ioctl's slot.
    let task = tokio::task::spawn_blocking(move || {
        let _permit = permit;
        binding.sign(nonce)
    });
    match timeout(DEADLINE, task).await {
        Ok(Ok(Some(raw))) if !raw.is_empty() && raw.len() <= 49_140 => {
            reply(200, format!(r#"{{"document":"{}"}}"#, STANDARD.encode(raw)))
        }
        _ => error(503),
    }
}

pub(crate) async fn http1<IO>(stream: IO, binding: Binding, slots: Arc<Semaphore>)
where
    IO: tokio::io::AsyncRead + tokio::io::AsyncWrite + Unpin + Send + 'static,
{
    let service = service_fn(move |req: Request<Incoming>| {
        let fut = handle(req, binding.clone(), slots.clone());
        async move { Ok::<_, Infallible>(fut.await) }
    });
    let _ = http1::Builder::new()
        .timer(TokioTimer::new())
        .header_read_timeout(Duration::from_secs(5))
        .max_headers(32)
        .max_buf_size(16 * 1024)
        .keep_alive(false)
        .serve_connection(TokioIo::new(stream), service)
        .await;
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;
    use clap::Parser;
    fn valid() -> String {
        format!(r#"{{"nonce":"{}"}}"#, STANDARD.encode([42; 32]))
    }
    fn post(data: String) -> Request<Full<bytes::Bytes>> {
        Request::post("/attestation")
            .header("host", "localhost")
            .header("content-type", "application/json")
            .body(Full::from(data))
            .unwrap()
    }
    #[test]
    fn activation_requires_tls_and_excludes_relay() {
        let mut cfg = Config::parse_from(["shim"]);
        assert!(!cfg.nitro_attestation);
        cfg.nitro_attestation = true;
        cfg.caution_attestation = false;
        assert!(cfg.check_attestation().is_err());
        cfg.tls_domain = Some("tee.zknoir.com".into());
        assert!(cfg.check_attestation().is_ok());
        cfg.caution_attestation = true;
        assert!(cfg.check_attestation().is_err());
    }
    #[tokio::test]
    async fn validation_and_fail_closed() {
        let slots = Arc::new(Semaphore::new(1));
        let mut binding = Binding::new("localhost", b"leaf");
        binding.mock = Some(|_, _| None);
        for body in [
            format!(r#"["{}"]"#, STANDARD.encode([42; 32])),
            r#"{"nonce":"!"}"#.into(),
            r#"{"nonce":"a","nonce":"b"}"#.into(),
            valid().replace('}', r#","user_data":"forbidden"}"#),
            valid().replace('}', r#","domain":"x"}"#),
            valid().replace('}', r#","certfp":"x"}"#),
            valid().replace('=', ""),
            valid().replace("o=", "p="),
            format!(r#"{{"nonce":"{}"}}"#, STANDARD.encode([7; 31])),
            format!(r#"{{"nonce":"{}"}}"#, STANDARD.encode([7; 33])),
        ] {
            assert_eq!(
                handle(post(body.clone()), binding.clone(), slots.clone())
                    .await
                    .status(),
                400,
                "{body}"
            );
        }
        let mut get = post(valid());
        *get.method_mut() = http::Method::GET;
        let mut host = post(valid());
        host.headers_mut().insert("host", "x".parse().unwrap());
        let mut ct = post(valid());
        ct.headers_mut().remove("content-type");
        let mut query = post(valid());
        *query.uri_mut() = "/attestation?x".parse().unwrap();
        for (r, s) in [
            (get, 405),
            (host, 400),
            (ct, 415),
            (query, 404),
            (post("a".repeat(1025)), 413),
            (post(valid()), 503),
        ] {
            assert_eq!(handle(r, binding.clone(), slots.clone()).await.status(), s);
        }
        binding.mock = Some(|_, _| Some(vec![0; 49141]));
        assert_eq!(
            handle(post(valid()), binding.clone(), slots.clone())
                .await
                .status(),
            503
        );
        if !std::path::Path::new("/dev/nsm").exists() {
            binding.mock = None;
            assert_eq!(handle(post(valid()), binding, slots).await.status(), 503);
        }
    }
    #[tokio::test]
    async fn timeout_keeps_slot_until_ioctl_returns() {
        let slots = Arc::new(Semaphore::new(1));
        let mut binding = Binding::new("localhost", b"leaf");
        binding.mock = Some(|_, _| {
            std::thread::sleep(DEADLINE + Duration::from_secs(1));
            None
        });
        assert_eq!(
            handle(post(valid()), binding.clone(), slots.clone())
                .await
                .status(),
            503
        );
        assert_eq!(
            handle(post(valid()), binding, slots.clone()).await.status(),
            429
        );
        let _ready = timeout(Duration::from_secs(2), slots.acquire())
            .await
            .unwrap()
            .unwrap();
    }
}
