import json
import os
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

import install
from app.main import create_app


@patch.dict(os.environ)
class Tests(unittest.TestCase):
    @patch("install.terraform_cli", return_value=nullcontext("terraform"))
    @patch("install.preflight")
    @patch("install.subprocess.check_output", return_value="tester@example.org\n")
    @patch("install.run")
    def test_cloud_shell_check(self, run, account, preflight, cli):
        os.environ["GOOGLE_CLOUD_QUOTA_PROJECT"] = "old-project"
        install.deploy("check", "example-project", "us-central1", "test-state")
        self.assertEqual(os.environ["GOOGLE_CLOUD_QUOTA_PROJECT"], "example-project")
        self.assertEqual(os.environ["CLOUDSDK_CORE_PROJECT"], "example-project")
        self.assertEqual([call.args[2] for call in run.call_args_list], ["init", "validate"])
        self.assertIn("-lockfile=readonly", run.call_args_list[0].args)
        self.assertEqual(account.call_args.args[0], ["gcloud", "config", "get-value", "account"])

    def test_principals(self):
        self.assertEqual(install.normalize_invoker("a@example.org"), "user:a@example.org")
        self.assertEqual(install.normalize_invoker("group:t@example.org"), "group:t@example.org")
        for bad in ("allUsers", "allAuthenticatedUsers", "bad:user:a@example.org"):
            with self.assertRaises(ValueError):
                install.normalize_invoker(bad)

    @patch("install.shutil.which", return_value=None)
    @patch("install.platform.system", return_value="Linux")
    @patch("install.platform.machine", return_value="x86_64")
    @patch("install.urlopen")
    def test_corrupt_cli_rejected(self, download, machine, system, which):
        os.environ["CLOUD_SHELL"] = "true"
        download.return_value.__enter__.return_value.read.side_effect = [b"invalid", b""]
        with patch("install.Path.home", return_value=Path(install.tempfile.gettempdir())):
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                with install.terraform_cli():
                    self.fail("Unverified binary accepted")

    def test_startup_does_not_read_firestore(self):
        reader = Mock()
        client = create_app(reader).test_client()
        self.assertEqual(client.get("/healthz").data, b"ok")
        reader.assert_not_called()

    @patch("install.shutil.which", return_value=None)
    @patch("install.run")
    def test_missing_tools_stop_before_init(self, run, which):
        with self.assertRaisesRegex(RuntimeError, "docker"):
            install.deploy("install", "example-project", "us-central1", "test-state", "user:a@example.org")
        run.assert_not_called()

    @patch("install.shutil.which", return_value="/bin/tool")
    @patch("install.subprocess.run")
    def test_login_failure(self, execute, which):
        execute.side_effect = [Mock(returncode=0), Mock(returncode=0), Mock(returncode=1)]
        with self.assertRaisesRegex(RuntimeError, "login"):
            install.preflight("install", "example-project")
        self.assertEqual(execute.call_args.kwargs["stdout"], install.subprocess.DEVNULL)
        execute.reset_mock()
        install.preflight("destroy", "example-project")
        execute.assert_not_called()

    def test_browser_contract(self):
        reader = Mock(side_effect=["one", "two"])
        client = create_app(reader).test_client()
        with client.get("/") as page:
            self.assertIn(b"/static/message.js", page.data)
            self.assertIn("Content-Security-Policy", page.headers)
        with client.get("/static/message.js") as script:
            self.assertIn(b"/api/message", script.data)
        with client.get("/static/style.css") as style:
            self.assertEqual(style.mimetype, "text/css")
        for value in ("one", "two"):
            self.assertEqual(client.get("/api/message").json, {"message": value})
        self.assertEqual(client.post("/api/message").status_code, 405)

    def test_failure(self):
        client = create_app(Mock(side_effect=[RuntimeError("secret"), None, ""])).test_client()
        for _ in range(3):
            response = client.get("/api/message")
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json, {"error": "Message unavailable"})

    @patch("install.terraform_cli", side_effect=lambda: nullcontext("terraform"))
    @patch("install.preflight", return_value=None)
    @patch("install.run")
    def test_install(self, run, preflight, cli):
        digest = "sha256:" + "a" * 64

        def build(*args):
            if args[0] == "docker":
                Path(args[args.index("--metadata-file") + 1]).write_text(
                    json.dumps({"containerimage.digest": digest}))

        run.side_effect = build
        args = ("example-project", "us-central1", "test-state", "user:a@example.org")
        install.deploy("install", *args[:-1], "a@example.org", quota_project="quota-project")
        self.assertEqual(os.environ["GOOGLE_CLOUD_QUOTA_PROJECT"], "quota-project")
        self.assertIn("-var=invoker=user:a@example.org", run.call_args.args)
        self.assertEqual(run.call_args.args[-1],
                         "-var=image=us-central1-docker.pkg.dev/example-project/hello/web@" + digest)
        run.reset_mock()
        install.deploy("destroy", *args)
        self.assertEqual([call.args[2] for call in run.call_args_list], ["init", "validate", "destroy"])
        self.assertEqual(run.call_args.args[-1],
                         "-var=image=us-central1-docker.pkg.dev/example-project/hello/web@sha256:" + "0" * 64)
        self.assertNotIn("-auto-approve", run.call_args.args)
        run.reset_mock()
        with self.assertRaises(ValueError):
            install.deploy("install", *args[:-1], "allUsers")
        run.assert_not_called()
