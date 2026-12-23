import os

import psycopg


def assign(pool_id, *principals):
    with psycopg.connect(os.environ["CREWLOOM_TEST_DATABASE_URL"]) as db:
        with db.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO core.service_pool_assignments (pool_id, principal)
                VALUES (%s, %s) ON CONFLICT DO NOTHING
            """, [(pool_id, principal) for principal in principals])


def revoke(pool_id, principal):
    with psycopg.connect(os.environ["CREWLOOM_TEST_DATABASE_URL"]) as db:
        db.execute("DELETE FROM core.service_pool_assignments WHERE pool_id=%s AND principal=%s",
                   (pool_id, principal))
