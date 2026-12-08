from market import db


def fresh(products=5, users=3):
    conn = db.connect()
    db.seed(conn, products=products, users=users)
    return conn
