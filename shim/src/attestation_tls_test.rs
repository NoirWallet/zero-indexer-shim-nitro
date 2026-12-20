use super::*;
use crate::{hub::HubClient, intercept::Diversion, proxy::CautionRelay};
use rustls::{
    server::ClientHello,
    sign::{CertifiedKey, SingleCertAndKey},
};
use std::sync::atomic::{AtomicUsize, Ordering};
use tokio::net::TcpListener;

#[derive(Debug)]
struct Rotating([Arc<CertifiedKey>; 2], AtomicUsize);
impl ResolvesServerCert for Rotating {
    fn resolve(&self, _: ClientHello<'_>) -> Option<Arc<CertifiedKey>> {
        Some(self.0[self.1.fetch_add(1, Ordering::SeqCst) % 2].clone())
    }
}

#[tokio::test]
async fn native_protocols_rotation_and_isolation() {
    let certs = ["old", "new"].map(|name| {
        let mut params = rcgen::CertificateParams::new(vec!["localhost".to_owned()]).unwrap();
        params
            .distinguished_name
            .push(rcgen::DnType::CommonName, name);
        let key_pair = rcgen::KeyPair::generate().unwrap();
        rcgen::CertifiedKey {
            cert: params.self_signed(&key_pair).unwrap(),
            key_pair,
        }
    });
    let roots = certs.each_ref().map(|c| c.cert.pem());
    let keys = certs.map(|c| {
        Arc::new(
            CertifiedKey::from_der(
                vec![c.cert.der().clone()],
                rustls::pki_types::PrivatePkcs8KeyDer::from(c.key_pair.serialize_der()).into(),
                &provider(),
            )
            .unwrap(),
        )
    });
    let mut challenge = serving_config(Arc::new(SingleCertAndKey::from(keys[0].clone())));
    challenge.alpn_protocols = vec![b"acme-tls/1".to_vec()];
    let tls = ServerTls {
        serving: Arc::new(serving_config(Arc::new(Rotating(
            keys,
            AtomicUsize::new(0),
        )))),
        challenge: Arc::new(challenge),
        domain: "localhost".into(),
        nitro: true,
    };
    let listen = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let backend = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let hub = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let diversion = Diversion {
        hub: HubClient::new(hub.local_addr().unwrap(), None).into(),
    };
    let port = listen.local_addr().unwrap().port();
    let task = tokio::spawn(crate::serve_with_shutdown(
        listen,
        backend.local_addr().unwrap(),
        Some(Arc::new(tls)),
        Some(Arc::new(diversion)),
        CautionRelay {
            enabled: false,
            ..Default::default()
        },
        true,
        Default::default(),
        std::future::pending(),
    ));
    let status = tokio::task::spawn_blocking(move || {
        std::process::Command::new("node")
            .args([
                "-e",
                include_str!("../tests/loopback.cjs"),
                &port.to_string(),
            ])
            .args(roots)
            .status()
            .unwrap()
    })
    .await
    .unwrap();
    assert!(status.success());
    for listener in [hub, backend] {
        assert!(
            tokio::time::timeout(Duration::from_millis(50), listener.accept())
                .await
                .is_err()
        );
    }
    task.abort();
}
