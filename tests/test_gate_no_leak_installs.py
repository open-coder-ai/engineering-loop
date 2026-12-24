"""Installing a package that neither the plan nor a manifest names is refused; the named ones and local ones pass."""
from no_leak_case import NoLeakCase

UNNAMED = [
    "npm install left-pad-evil",
    "npm i left-pad-evil",
    "npm add -D left-pad-evil@1.0.0",
    "npm --prefix web install left-pad-evil",
    "npm install -g left-pad-evil",
    "npm install react left-pad-evil",
    "npm install alias@npm:left-pad-evil",
    "npm install someone/left-pad",
    "npm install https://x.example/pkg.tgz",
    "pnpm add left-pad-evil",
    "yarn add left-pad-evil",
    "yarn global add left-pad-evil",
    "bun add left-pad-evil",
    "pip install reqeusts",
    "pip3 install 'reqeusts>=2'",
    "pip install -U reqeusts[socks]==2.0",
    "pip --no-cache-dir install reqeusts",
    "python3 -m pip install reqeusts",
    "python -m pip install -r requirements.txt reqeusts",
    "uv pip install reqeusts",
    "uv add reqeusts",
    "uv tool install reqeusts",
    "pipx install reqeusts",
    "poetry add reqeusts",
    "pip install git+https://x.example/o/r.git",
    "pip install -e git+https://x.example/o/r.git#egg=r",
    "cargo add serde-evil",
    "cargo install serde-evil",
    "cargo install --git https://x.example/o/r",
    "go get example.com/evil@latest",
    "go install example.com/evil/cmd@v1.0.0",
    "gem install evil-gem",
    "composer require evil/pkg",
    "P=reqeusts; pip install $P",
    'pip install "$NOT_SET"',
    "npm ci && npm install left-pad-evil",
    "cd sub && pip install reqeusts",
    "env CI=1 timeout 60 pip install reqeusts",
    "bash -c 'npm install left-pad-evil'",
]
NAMED = [
    "npm install react@18.3.1",
    "npm install --save-exact @types/node",
    "npm install zod",
    "pip install httpx==0.27.0",
    "pip install 'Requests'",
    "uv add rich",
    "npm install ./packages/local",
    "npm install ../shared",
    "pip install -e ./pkg",
    "pip install dist/demo-0.1-py3-none-any.whl",
    "pip install -U pip setuptools wheel",
    "npm install -g npm@latest",
    "go get -u ./...",
    "go install ./cmd/demo",
    "cargo install --path .",
    "pip install -r \"$REQUIREMENTS\"",
    "pip install -c constraints.txt -r requirements.txt",
    "pip download reqeusts --no-deps -d /tmp/x",
    "npm view left-pad-evil",
    "pip show reqeusts",
]


class Installs(NoLeakCase):
    """The plan names httpx, zod and left-pad; the manifests name react, @types/node, requests and rich."""

    def test_a_package_nothing_names_is_refused(self):
        self.assert_all_refused(UNNAMED, "name it in backticks")

    def test_a_named_or_local_package_passes(self):
        self.assert_all_pass(NAMED)

    def test_without_a_plan_the_manifests_still_count(self):
        self.git("checkout", "-q", "main")
        self.assert_all_pass(["npm install react", "pip install requests"])
        self.assertIn("name it in backticks", self.reason("npm install zod"))
