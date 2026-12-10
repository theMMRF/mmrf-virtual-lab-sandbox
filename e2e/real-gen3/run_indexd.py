"""Run IndexD for the real-Gen3 test on port 8080.

Env: INDEXD_DB (SQLAlchemy URL), INDEXD_USERS ("user:pass,..."),
ARBORIST_URL (optional), INDEXD_ENFORCE_READ_AUTHZ (optional).
"""

import os

os.environ.setdefault("HOSTNAME", "localhost")

from indexd import get_app  # noqa: E402
from indexd.alias.drivers.alchemy import SQLAlchemyAliasDriver  # noqa: E402
from indexd.auth.drivers.alchemy import SQLAlchemyAuthDriver  # noqa: E402
from indexd.auth.errors import AuthError  # noqa: E402
from indexd.index.drivers.alchemy import SQLAlchemyIndexDriver  # noqa: E402

db = os.environ["INDEXD_DB"]
config = {
    "JSONIFY_PRETTYPRINT_REGULAR": False,
    "INDEX": {
        "driver": SQLAlchemyIndexDriver(
            db,
            index_config={
                "DEFAULT_PREFIX": "dg.MMRF/",
                "PREPEND_PREFIX": True,
                "ADD_PREFIX_ALIAS": False,
            },
        )
    },
    "ALIAS": {"driver": SQLAlchemyAliasDriver(db)},
    "DIST": [],
}
auth = SQLAlchemyAuthDriver(db, arborist=os.environ.get("ARBORIST_URL") or None)
# Tables are created below; skip the Alembic run, which reads its own settings.
app = get_app({"config": config, "auth": auth, "AUTO_MIGRATE": False})

from indexd.auth.drivers.alchemy import Base as AuthBase  # noqa: E402
from indexd.alias.drivers.alchemy import Base as AliasBase  # noqa: E402

from indexd.index.drivers.alchemy import Base as IndexBase  # noqa: E402

IndexBase.metadata.create_all(config["INDEX"]["driver"].engine)
AuthBase.metadata.create_all(auth.engine)
AliasBase.metadata.create_all(config["ALIAS"]["driver"].engine)

for pair in filter(None, os.environ.get("INDEXD_USERS", "").split(",")):
    user, password = pair.split(":", 1)
    try:
        auth.add(user, password)
    except AuthError:
        pass

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, threaded=True)
