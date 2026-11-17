"""lab_run 단계 진행(상태 기계)·구간 기록·결과 연결. python3 -m unittest test_lab_run"""
import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import lab_check
import lab_run


def res(exit_=0, fails=(), warns=(), checks=(), facts=None):
    items = [{"id": i, "status": "FAIL", "check": i, "detail": f"{i} 문제", "fix": f"{i} 조치"} for i in fails]
    items += [{"id": i, "status": "WARN", "check": i, "detail": "", "fix": ""} for i in warns]
    items += [dict(c) for c in checks]
    return {"exit": exit_, "facts": facts or {}, "checks": items}


class Fake:
    """lab_check 호출을 기록하고 하위 명령별로 미리 정한 결과를 돌려준다."""

    def __init__(self):
        self.calls = []
        self.answers = {}

    def __call__(self, argv):
        self.calls.append(argv)
        r = self.answers.get(argv[0], res())
        return json.loads(json.dumps(r))


class LabRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = Path(self.tmp.name) / "lab"
        self.plan = Path(self.tmp.name) / "plan.csv"
        self.plan.write_text("id,minutes,glasses,seat,note\n1,10,off,,대조\n2,10,on,P2,켬\n", encoding="utf-8")
        self.fake = Fake()
        p = mock.patch.object(lab_run, "run_check", self.fake)
        p.start()
        self.addCleanup(p.stop)
        clock = iter(range(int(time.time()), 2**40, 61))   # 명령마다 61초씩 흐르는 시계(구간 길이 > 0)
        c = mock.patch.object(lab_run, "time", mock.Mock(time=lambda: float(next(clock)), sleep=lambda s: None))
        c.start()
        self.addCleanup(c.stop)
        q = mock.patch.object(lab_check, "signull_dirs", lambda: (None, None))
        q.start()
        self.addCleanup(q.stop)

    def run_cmd(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = lab_run.main(["--dir", str(self.d), *argv])
        return code, json.loads(buf.getvalue()) if buf.getvalue().strip() else None

    def state(self):
        return json.loads((self.d / "state.json").read_text(encoding="utf-8"))

    def test_full_day_flow(self):
        _, out = self.run_cmd("init", "--plan", str(self.plan))
        self.assertEqual(out["plan"], ["1", "2"])
        self.assertEqual(out["next"]["stage"], "preflight")

        # preflight FAIL(P5) 이면 멈춤, 사람이 이유를 남기고 수용하면 넘어감
        self.fake.answers["preflight"] = res(1, fails=["P5"])
        code, out = self.run_cmd("check")
        self.assertEqual((code, out["advanced"], out["fail"][0]["id"]), (1, False, "P5"))
        self.assertEqual(self.state()["stage"], "preflight")
        code, _ = self.run_cmd("check", "--accept", "P5", "--reason", "테더링으로 우회")
        self.assertEqual(self.state()["stage"], "sensors")

        # sensors: lab_check all
        self.fake.answers["all"] = res(2, warns=["L6"], facts={"gateway_id": "pr1-abcd1234", "seq": 5, "token": "x"})
        _, out = self.run_cmd("check")
        self.assertTrue(out["advanced"])
        self.assertEqual(out["facts"], {"gateway_id": "pr1-abcd1234", "seq": 5})   # 맞춰 보기용 키만
        self.assertIn("server --ssh", json.dumps(out["next"])) if lab_run.os.environ.get("LAB_SSH") else \
            self.assertIn("docker compose logs", out["next"]["human"])

        # server: 로그 없으면 check FAIL, 붙여 넣은 파일을 저장하면 판정 후 넘어감
        code, out = self.run_cmd("check")
        self.assertEqual(out["fail"][0]["id"], "S0")
        pasted = Path(self.tmp.name) / "pasted.log"
        pasted.write_text('analyzer | {"event": "gateway_session"}\n', encoding="utf-8")
        _, out = self.run_cmd("server", str(pasted))
        self.assertTrue(out["advanced"])
        self.assertTrue(Path(out["saved"]).name.startswith("server-"))
        self.assertEqual(self.fake.calls[-1][0], "server")

        # measure: 다음 할 일은 계획 구간 1 → seg start → watch(안경 없음 기대) → seg end
        _, out = self.run_cmd("next")
        self.assertEqual(out["segment"]["id"], "1")
        self.assertEqual(out["run"], f"{lab_run.ME} seg start")
        _, out = self.run_cmd("seg", "start")
        self.assertEqual(out["started"]["glasses"], "off")
        with self.assertRaises(SystemExit):
            self.run_cmd("seg", "start")   # 진행 중 두 번 시작 불가
        _, out = self.run_cmd("watch")
        self.assertIn("--expect-no-glasses", self.fake.calls[-1])
        self.fake.answers["records"] = res(1, fails=["R3"])
        _, out = self.run_cmd("seg", "end")
        self.assertTrue(out["invalid_candidate"])
        self.assertEqual(self.fake.calls[-2][-1], "--expect-no-glasses")
        self.assertIn("R3", self.state()["flags"]["1"][0])

        # 구간 2: 시작 후 사람이 중단 → 같은 구간 다시 → 끝나면 close 단계
        self.fake.answers["records"] = res()
        self.run_cmd("seg", "start")
        with self.assertRaises(SystemExit):
            self.run_cmd("seg", "abort")   # 이유 없으면 거부
        self.assertEqual(self.state()["current"]["id"], "2")
        self.run_cmd("seg", "abort", "--reason", "안경 배터리 꺼짐")
        _, out = self.run_cmd("next")
        self.assertEqual(out["segment"]["id"], "2")
        self.run_cmd("seg", "start")
        _, out = self.run_cmd("seg", "end")
        self.assertIn("--expect-glasses", self.fake.calls[-2])
        self.assertEqual(self.state()["stage"], "close")

        # close: L1 INFO(창 닫힘)이 정상, 꺼진 뒤 L5·L8 FAIL 은 무시
        self.fake.answers["laptop"] = res(1, fails=["L5", "L8"], checks=[{"id": "L1", "status": "INFO", "check": "",
                                                                       "detail": "창이 닫힘([종료])", "fix": ""}])
        _, out = self.run_cmd("next")
        self.assertIn("since", out["then_server"].get("human", "") + out["then_server"].get("run", ""))
        _, out = self.run_cmd("check")
        self.assertTrue(out["advanced"], out)
        self.assertEqual(self.state()["stage"], "result")

        # finish: 구간표 CSV 를 lab_check 형식으로 쓰고 result 를 서버 로그와 함께 부름
        self.fake.answers["result"] = res(1, facts={"segment_verdicts": {"1": "무효", "2": "유효"}})
        _, out = self.run_cmd("finish")
        self.assertEqual(out["verdicts"], {"1": "무효", "2": "유효"})
        argv = self.fake.calls[-1]
        self.assertEqual(argv[0], "result")
        self.assertIn("--server", argv)
        segs = lab_check.load_segments(argv[1], "2000-01-01")   # 실제 파서로 읽힘
        self.assertEqual([(s["id"], s["glasses"], s["seat"]) for s in segs], [("1", "off", ""), ("2", "on", "P2")])
        report = (self.d / "report.md").read_text(encoding="utf-8")
        for want in ("| 1 | off |", "R3 R3 문제", "| 무효 |", "수용(preflight): P5 — 테더링으로 우회",
                     "구간 2", "안경 배터리 꺼짐", "SKIP 은 통과 아님"):
            self.assertIn(want, report)
        self.assertEqual(self.state()["stage"], "done")
        self.assertNotIn('"token"', (self.d / "journal.jsonl").read_text(encoding="utf-8"))

    def test_guards(self):
        self.run_cmd("init", "--plan", str(self.plan))
        with self.assertRaises(SystemExit):
            self.run_cmd("init", "--plan", str(self.plan))   # 덮어쓰지 않음
        with self.assertRaises(SystemExit):
            self.run_cmd("seg", "start")   # measure 단계 전
        with self.assertRaises(SystemExit):
            self.run_cmd("check", "--accept", "P5")   # 이유 없는 수용
        with self.assertRaises(SystemExit):
            self.run_cmd("skip", "sensors", "--reason", "x")   # 현재 단계만
        _, out = self.run_cmd("skip", "preflight", "--reason", "어제 확인")
        self.assertEqual(out["next"]["stage"], "sensors")
        with self.assertRaises(SystemExit):
            self.run_cmd("finish")   # 끝까지 안 감

    def test_next_overdue_segment_says_end(self):
        self.run_cmd("init", "--plan", str(self.plan))
        st = self.state()
        st["stage"] = "measure"
        now = time.time()
        st["current"] = {**st["plan"][0], "t0": now - 11 * 60 + 30, "start": "x"}
        lab_run.save(self.d, st)
        out = lab_run.next_action(st, self.d, now + 60)
        self.assertEqual(out["run"], f"{lab_run.ME} seg end")
        self.assertEqual(lab_run.since_minutes(st, now), "21m")


class RunCheckTest(unittest.TestCase):
    def test_errors_become_fail_rows(self):
        out = lab_run.run_check(["no-such-command"])
        self.assertEqual((out["exit"], out["checks"][0]["id"]), (1, "X0"))
        with mock.patch.object(lab_check, "main", side_effect=RuntimeError("boom")):
            out = lab_run.run_check(["laptop"])
        self.assertIn("RuntimeError: boom", out["checks"][0]["detail"])

    def test_default_plan_parses(self):
        plan = lab_run.load_plan(lab_run.DEFAULT_PLAN)
        self.assertGreaterEqual(len(plan), 1)


if __name__ == "__main__":
    unittest.main()
