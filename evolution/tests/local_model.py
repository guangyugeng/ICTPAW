"""Optional real intranet test. Expects a deterministic instruction-following chat model."""

import json
import tempfile

from evolution.service import Center
from evolution.tests.fixture import prompt


def main():
    with tempfile.TemporaryDirectory() as tmp:
        c = Center(tmp, lambda _: True)
        try:
            for i, proposal in enumerate(("rules", "model")):
                t = prompt()
                t.update(name=f"copy-{i}", proposal=proposal, rounds=1, rule="exact")
                k = c.submit("a", "author", str(i), t)
                assert c.run_one()
                j = c.db.detail(k)
                assert j["state"] in ["blocked", "review"], j["message"]
                print(json.dumps(j["result"], ensure_ascii=False))
                if i == 0:
                    assert j["state"] == "review"
                    c.review(k, "b", True, "ok")
                    run = c.run_asset("a", "author", "invoke", t["name"], "Apricot")
                    assert c.run_one()
                    resp = c.db.detail(run)
                    assert resp["state"] == "completed", resp["message"]
                    print("live output", resp["result"]["output"])
                else:
                    assert any(
                        e["type"] == "candidate" and e["data"]["source"] == "model"
                        for e in j["events"]
                    )
            print("costs", c.db.costs())
            assert sum(r["proposals"] for r in c.db.costs()["series"]) > 0
            assert sum(r["live"] for r in c.db.costs()["series"]) == resp["tokens"]
            print("MODEL TEST PASS")
        finally:
            c.close()


if __name__ == "__main__":
    main()
