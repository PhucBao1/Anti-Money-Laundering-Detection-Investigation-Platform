"""
An alert that routes nowhere is not an alert.

Before this, the platform had NINE alert rules, and:

  * `prometheus.yml` had no `alerting:` block, so every one of them fired into nothing;
  * `alert_rules.yml` was not even MOUNTED into the container, so they were never LOADED —
    Prometheus logs one line about the missing file and starts anyway.

Both are the same class of failure as everything else this platform has been bitten by: the
component was up, the config was valid, the dashboards were green, and the thing did not work.

AND THE RULES THAT MATTERED DID NOT EXIST
-----------------------------------------
Every original rule fires when something BREAKS — a process is down, latency is up, errors are up.
The failures that actually cost this platform did none of that. They returned 200, in four
milliseconds, with a plausible score:

  * another project's Redis owned the DNS name `redis`, our services read ITS keyspace, and a
    seeded money mule with 1,400 outgoing transfers was APPROVED. Redis was up and answering.
  * the sigmoid saturated, and the top 1,097 rows of the alert queue were ordered by float ties.

So the rules for SILENT failure are pinned here by name.
"""
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[2]
PROMETHEUS = ROOT / "platform" / "infra" / "observability" / "prometheus" / "prometheus.yml"
RULES = ROOT / "platform" / "infra" / "observability" / "prometheus" / "alert_rules.yml"
ALERTMANAGER = ROOT / "platform" / "infra" / "observability" / "alertmanager" / "alertmanager.yml"
COMPOSE = ROOT / "platform" / "compose" / "docker-compose.monitor.yml"


def _rules() -> list[dict]:
    doc = yaml.safe_load(RULES.read_text())
    return [rule for group in doc["groups"] for rule in group["rules"] if "alert" in rule]


def test_prometheus_actually_routes_its_alerts_somewhere():
    """The block that did not exist. Nine rules evaluated, changed state, and told nobody."""
    config = yaml.safe_load(PROMETHEUS.read_text())

    assert "alerting" in config, (
        "prometheus.yml has no `alerting:` block. Its rules fire into nothing — and Prometheus "
        "will not tell you, because from its point of view nothing is wrong.")
    targets = config["alerting"]["alertmanagers"][0]["static_configs"][0]["targets"]
    assert any("alertmanager" in t for t in targets)


def test_the_rules_file_is_mounted_into_the_container():
    """
    `rule_files: /etc/prometheus/alert_rules.yml` pointed at a path that was not in the image and
    was not mounted. The rules were never LOADED. Prometheus logs a line and starts.
    """
    compose = yaml.safe_load(COMPOSE.read_text())
    mounts = compose["services"]["prometheus"]["volumes"]
    assert any("alert_rules.yml" in m for m in mounts), (
        "alert_rules.yml is referenced by prometheus.yml and mounted by nobody")


def test_there_is_an_alertmanager_to_route_to():
    compose = yaml.safe_load(COMPOSE.read_text())
    assert "alertmanager" in compose["services"]


def test_every_alert_reaches_a_receiver():
    """
    A rule with a severity nothing matches is a rule that Alertmanager silently drops on the last
    hop — which is indistinguishable, from outside, from a rule that never fired.
    """
    config = yaml.safe_load(ALERTMANAGER.read_text())
    receivers = {r["name"] for r in config["receivers"]}

    assert config["route"]["receiver"] in receivers, "the default route goes to a receiver that does not exist"
    for route in config["route"].get("routes", []):
        assert route["receiver"] in receivers, f"{route} routes to a receiver that does not exist"

    # And every severity a rule can emit must be matched by SOME route, or fall to the default.
    severities = {r["labels"]["severity"] for r in _rules() if "severity" in r.get("labels", {})}
    assert severities <= {"critical", "warning", "info"}, (
        f"a rule uses a severity no route matches: {severities}")


@pytest.mark.parametrize("name", [
    "GNNEmbeddingsMissing",
    "SilentModelDegradation",
    "OnlineStoreEmpty",
    "AuditEventsLost",
])
def test_the_silent_failures_have_alerts(name):
    """
    THE point of this file. Each of these corresponds to a real failure this platform suffered, and
    every one of them kept returning 200 at normal latency while it was happening.
    """
    assert name in {r["alert"] for r in _rules()}, (
        f"{name} has no alert rule. The failure it names does not raise, does not slow anything "
        f"down, and does not change a status code — so nothing else will catch it.")


def test_the_embedding_miss_alert_measures_a_RATIO_not_a_count():
    """
    A COUNT of misses grows with traffic and says nothing. On a busy day, a healthy platform at 3%
    misses generates more of them than a dead batch job did on a quiet one. The signal is the
    PROPORTION: a few percent is genuinely new accounts; ninety percent is a dead job.
    """
    rule = next(r for r in _rules() if r["alert"] == "GNNEmbeddingsMissing")
    expr = rule["expr"]

    assert "gnn_embedding_misses_total" in expr
    assert "gnn_embedding_hits_total" in expr, (
        "the alert counts misses without dividing by attempts — it will fire on a busy Tuesday "
        "and stay quiet through an outage on a Sunday")
    assert "clamp_min" in expr, "a zero denominator would make this fire on an idle platform"


def test_an_outage_does_not_page_four_times():
    """
    When the scoring API is down, its latency is also high, its error rate is also high, and its
    decision rate is also zero. Four pages for one incident is how an on-call engineer learns to
    mute the channel — and the next real alert arrives into a muted room.
    """
    config = yaml.safe_load(ALERTMANAGER.read_text())
    assert config.get("inhibit_rules"), "nothing is inhibited; one outage will page several times"

    sources = [r["source_matchers"][0] for r in config["inhibit_rules"]]
    assert any("ScoringAPIDown" in s for s in sources)


def test_no_webhook_url_is_committed():
    """A Slack webhook in a repository is a Slack webhook anyone can post to."""
    text = ALERTMANAGER.read_text()
    assert "hooks.slack.com" not in text
    assert "${SLACK_WEBHOOK_URL}" in text
