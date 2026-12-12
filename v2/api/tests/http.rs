use serde_json::{Value, json};
use std::net::SocketAddr;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
};

async fn start(url: String) -> SocketAddr {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    tokio::spawn(async move { axum::serve(listener, api::router(url)).await.unwrap() });
    addr
}

async fn request(addr: SocketAddr, line: &str, status: u16) -> (String, Value) {
    let mut tcp = TcpStream::connect(addr).await.unwrap();
    tcp.write_all(
        format!("{line} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n").as_bytes(),
    )
    .await
    .unwrap();
    let mut raw = String::new();
    tcp.read_to_string(&mut raw).await.unwrap();
    let (headers, body) = raw.split_once("\r\n\r\n").unwrap();
    assert!(headers.starts_with(&format!("HTTP/1.1 {status} ")));
    let id = headers
        .lines()
        .find_map(|h| h.strip_prefix("x-request-id: "))
        .unwrap();
    assert!(!id.is_empty());
    (id.into(), serde_json::from_str(body).unwrap())
}

#[tokio::test]
async fn postgres_health() {
    let url = std::env::var("V2_API_TEST_URL").unwrap();
    assert!(url.ends_with("/v2_api_test"));
    let mut c = store::connect(&url).await.unwrap();
    store::migrate(&mut c).await.unwrap();
    let addr = start(url.clone()).await;
    let (_, body) = request(addr, "GET /api/v2/health", 200).await;
    assert_eq!(
        body,
        json!({"version":env!("CARGO_PKG_VERSION"),"database_ok":true,"migration_version":1})
    );

    for (n, code, message) in [
        (3, "MIGRATION_HISTORY_INVALID", "Lịch sử migration"),
        (2, "DATABASE_NEWER", "CSDL mới hơn"),
    ] {
        c.execute("INSERT INTO v2.schema_migrations VALUES ($1)", &[&n])
            .await
            .unwrap();
        let (_, error) = request(addr, "GET /api/v2/health", 503).await;
        for args in [vec![], vec!["migrate"]] {
            let result = std::process::Command::new(env!("CARGO_BIN_EXE_api"))
                .env("V2_DATABASE_URL", &url)
                // Invalid bind also prevents a regression from hanging this test.
                .env("V2_BIND", "invalid")
                .args(args)
                .output()
                .unwrap();
            assert!(!result.status.success());
            assert!(String::from_utf8_lossy(&result.stderr).contains(message));
        }
        let rows = c
            .query(
                "SELECT version FROM v2.schema_migrations ORDER BY version",
                &[],
            )
            .await
            .unwrap();
        assert_eq!(
            rows.iter().map(|r| r.get::<_, i32>(0)).collect::<Vec<_>>(),
            [1, n]
        );
        c.execute("DELETE FROM v2.schema_migrations WHERE version=$1", &[&n])
            .await
            .unwrap();
        assert_eq!(error["code"], code);
        assert_eq!(error["database_ok"], true);
        assert_eq!(
            error["migration_version"],
            if n == 2 { json!(2) } else { Value::Null }
        );
    }
    assert_eq!(request(addr, "GET /api/v2/health", 200).await.1, body);
}

#[tokio::test]
async fn public_errors() {
    let addr = start("SELECT private /internal/stack".into()).await;
    let (first, body) = request(addr, "GET /api/v2/health", 503).await;
    assert_eq!(
        body,
        json!({"version":env!("CARGO_PKG_VERSION"),"database_ok":false,"migration_version":null,"status":503,"code":"DATABASE_UNAVAILABLE","message":"Chưa đọc được trạng thái cơ sở dữ liệu"})
    );
    let (second, body) = request(addr, "GET /internal/stack", 404).await;
    assert_ne!(first, second);
    assert_eq!(
        body,
        json!({"status":404,"code":"NOT_FOUND","message":"Không tìm thấy đường dẫn"})
    );
    let (_, body) = request(addr, "POST /api/v2/health", 405).await;
    assert_eq!(
        body,
        json!({"status":405,"code":"METHOD_NOT_ALLOWED","message":"Phương thức không được hỗ trợ"})
    );
}
