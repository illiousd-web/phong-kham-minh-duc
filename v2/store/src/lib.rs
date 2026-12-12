use tokio_postgres::{Client, Config, Error, GenericClient, NoTls};

const STEPS: &[&str] = &[include_str!("../migrations/001.sql")];

pub async fn connect(url: &str) -> Result<Client, Box<dyn std::error::Error + Send + Sync>> {
    let config = url.parse::<Config>()?;
    if !matches!(
        config.get_dbname(),
        Some("minhduc_v2" | "v2_store_test" | "v2_api_test")
    ) {
        return Err("Cần CSDL riêng cho V2".into());
    }
    let (client, connection) = config.connect(NoTls).await?;
    tokio::spawn(async move {
        let _ = connection.await;
    });
    Ok(client)
}

pub async fn version(c: &impl GenericClient) -> Result<i32, Error> {
    if !c
        .query_one(
            "SELECT to_regclass('v2.schema_migrations') IS NOT NULL",
            &[],
        )
        .await?
        .try_get::<_, bool>(0)?
    {
        return Ok(0);
    }
    c.query_one(
        "SELECT COALESCE(MAX(version),0) FROM v2.schema_migrations",
        &[],
    )
    .await?
    .try_get(0)
}

pub const LATEST: i32 = STEPS.len() as i32;

pub async fn migrate(c: &mut Client) -> Result<(), Error> {
    apply(c, STEPS).await
}

async fn apply(c: &mut Client, steps: &[&str]) -> Result<(), Error> {
    loop {
        let tx = c.transaction().await?;
        // Re-read after obtaining the database-wide lock on every step.
        tx.query_one("SELECT pg_advisory_xact_lock(20261212, 2)", &[])
            .await?;
        let current = version(&tx).await?;
        let Some(sql) = steps.get(current as usize) else {
            return tx.commit().await;
        };
        tx.batch_execute(sql).await?;
        tx.execute(
            "INSERT INTO v2.schema_migrations(version) VALUES ($1)",
            &[&(current + 1)],
        )
        .await?;
        tx.commit().await?;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn postgres_migration() {
        let url = std::env::var("V2_STORE_TEST_URL").unwrap();
        assert_eq!(
            url.parse::<Config>().unwrap().get_dbname(),
            Some("v2_store_test")
        );
        let mut a = connect(&url).await.unwrap();
        let mut b = connect(&url).await.unwrap();
        a.batch_execute("DROP TABLE IF EXISTS v2.schema_migrations; DROP SCHEMA IF EXISTS v2")
            .await
            .unwrap();
        assert_eq!(version(&a).await.unwrap(), 0);
        assert!(
            apply(
                &mut a,
                &[concat!(
                    include_str!("../migrations/001.sql"),
                    " SELECT 1/0;"
                )]
            )
            .await
            .is_err()
        );
        assert!(
            a.query_one("SELECT to_regnamespace('v2') IS NULL", &[])
                .await
                .unwrap()
                .get::<_, bool>(0)
        );
        tokio::try_join!(migrate(&mut a), migrate(&mut b)).unwrap();
        migrate(&mut a).await.unwrap();
        assert_eq!(version(&a).await.unwrap(), 1);
        assert!(
            apply(
                &mut a,
                &[
                    STEPS[0],
                    "INSERT INTO v2.schema_migrations VALUES (2); SELECT 1/0;"
                ]
            )
            .await
            .is_err()
        );
        assert_eq!(version(&a).await.unwrap(), 1);
        assert_eq!(
            a.query("SELECT version FROM v2.schema_migrations", &[])
                .await
                .unwrap()
                .len(),
            1
        );
    }
}
