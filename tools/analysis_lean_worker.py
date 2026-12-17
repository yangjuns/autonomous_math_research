"""Restricted Lean 4.19 analysis checker for the dedicated, offline build user.

Only the worker adds compiler directives. Input never supplies a command line,
module name, file name or a search path. Both runs elaborate the same bytes
from stdin in separate, read-only mount namespaces with no host network.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import tempfile


BASE = Path("/srv/analysis")
WORK = BASE / "work"
MAX_SOURCE = 16384
MAX_LOG = 131072
ALLOWED = frozenset(("propext", "Classical.choice", "Quot.sound"))
POLICY = """First line import Mathlib, exactly one theorem candidate with explicit
parenthesized binders. End statement line with := by. Use lowercase single-letter
variables (optional digits), hypotheses such as hx_pos. No comments, commands,
attributes, strings, implicit binders or placeholders. Use one indented tactic
per line, optional · bullets. Basic arithmetic, inequalities, ℝ ℕ ℤ, functions,
∀ ∃, interval integrals, Polynomial.eval and standard Real functions are allowed.
Use ring, ring_nf, linarith, nlinarith, positivity, norm_num, field_simp, simp,
simp_all, assumption, exact, apply, rw, intro, constructor, left, right, rfl,
omega, norm_cast, push_cast, use, funext, ext or have. No tactic combinators."""

# Names accepted in terms are mathematical constants or local identifiers.
# Unknown names never become implicit declarations. No dotted namespace wildcard.
CONSTANTS = frozenset("""
ℝ ℤ ℕ ℚ ℂ Nat Int Real Polynomial Set Finset ℕ∞
True False And Or Not Iff Eq Ne abs max min id Function.Injective Function.Surjective
Continuous ContinuousOn Differentiable DifferentiableAt DifferentiableOn HasDerivAt
HasDerivWithinAt deriv derivWithin Monotone StrictMono Antitone StrictAnti
ConvexOn ConcaveOn Integrable IntervalIntegrable Summable IsClosed IsCompact
Set.Icc Set.Ico Set.Ioo Set.Ioc Set.Ici Set.Ioi Set.Iic Set.Iio Set.uIcc Set.univ
MeasureTheory.volume MeasureTheory.Integrable MeasureTheory.IntegrableOn
intervalIntegral.integral_const intervalIntegral.integral_add intervalIntegral.integral_sub
intervalIntegral.integral_mul_const intervalIntegral.integral_const_mul
intervalIntegral.integral_symm intervalIntegral.integral_same intervalIntegral.integral_mono_on
Real.sqrt Real.exp Real.log Real.sin Real.cos Real.tan Real.pi Real.rpow Real.abs_eq
Real.sqrt_nonneg Real.sq_sqrt Real.sqrt_sq Real.sqrt_sq_eq_abs Real.sqrt_le_sqrt
Real.exp_pos Real.exp_zero Real.exp_add Real.exp_le_exp Real.log_one Real.log_exp
Real.log_pos Real.sin_zero Real.cos_zero Real.sin_sq_add_cos_sq Real.pi_pos
Polynomial.eval Polynomial.eval₂ Polynomial.C Polynomial.X Polynomial.derivative
Polynomial.natDegree Polynomial.degree Polynomial.coeff Polynomial.comp
Polynomial.eval_add Polynomial.eval_mul Polynomial.eval_sub Polynomial.eval_pow
Polynomial.eval_X Polynomial.eval_C Polynomial.eval_zero Polynomial.eval_one
Polynomial.eval_neg Polynomial.eval_sum Polynomial.eval_eq_sum_range
Finset.range Finset.Icc Finset.univ Finset.sum_nonneg Finset.sum_le_sum
Finset.sum_add_distrib Finset.sum_mul Finset.mul_sum Finset.sum_sub_distrib
Nat.succ Nat.cast Nat.cast_add Nat.cast_mul Nat.cast_zero Nat.cast_one Nat.zero_le
le_rfl le_refl le_of_lt lt_of_le_of_lt lt_of_lt_of_le le_trans lt_trans le_antisymm
le_total le_or_gt lt_or_ge lt_irrefl le_of_not_gt not_lt_of_ge not_le_of_gt
ne_of_gt ne_of_lt eq_of_le_of_ge eq_comm Eq.refl Eq.symm Eq.trans congrArg congrFun
add_nonneg add_pos mul_nonneg mul_pos div_nonneg div_pos sub_nonneg sub_pos
neg_nonneg neg_nonpos pow_nonneg pow_pos sq_nonneg mul_self_nonneg
abs_nonneg abs_pos abs_le abs_lt abs_add abs_sub abs_sub_comm abs_mul abs_div
le_abs_self neg_le_abs abs_of_nonneg abs_of_nonpos abs_of_pos abs_of_neg
max_le le_max_left le_max_right min_le_left min_le_right le_min
add_comm add_assoc add_left_comm mul_comm mul_assoc mul_left_comm add_mul mul_add
zero_add add_zero zero_mul mul_zero one_mul mul_one sub_self sub_zero sub_eq_add_neg
div_eq_mul_inv div_one mul_div_cancel₀ div_mul_cancel₀ div_self pow_two pow_one
pow_zero pow_succ pow_add one_pow zero_pow two_mul mul_two mul_le_mul mul_le_mul_of_nonneg_left
mul_le_mul_of_nonneg_right add_le_add add_le_add_left add_le_add_right
sub_le_iff_le_add le_sub_iff_add_le div_le_iff₀ le_div_iff₀ one_pos zero_le_one
Or.inl Or.inr And.intro Iff.intro False.elim not_false_eq_true
""".split())
METHODS = frozenset("""
eval coeff natDegree degree derivative comp toFun val symm trans mp mpr left right
le ne ne' lt add sub mul div pow neg const_mul mul_const norm continuous
continuousOn intervalIntegrable mono mono_set
""".split())
NAME = re.compile(r"(?:[a-z][0-9]{0,3}|(?:h|[a-z]_)[a-zA-Z0-9_]{1,40}|eps|delta|alpha|beta|gamma|lo|hi|mid)")
ATOM = r"[A-Za-z][a-zA-Z0-9_₀₂]*"
TOKEN = re.compile(rf"{ATOM}(?:\.{ATOM})*|[0-9]{{1,8}}|\.\.|=>|<=|>=|->|:=|"
                   r"[ℝℤℚℕℂ∀∃∫∑∏∈→↔←≤≥≠∧∨¬λ↦↑⁻¹⟨⟩π∞(),:\[\]|+*/^=<>-]")
BIND = {"∀", "∃", "λ", "fun", "∫", "∑", "∏"}
SIMPLE = frozenset("rfl assumption constructor left right contradiction positivity ring omega norm_cast".split())
REDUCE = frozenset("simp simp_all norm_num field_simp push_cast ring_nf linarith nlinarith rw".split())
TERMS = frozenset("exact apply use exact_mod_cast".split())
INTRO = frozenset("intro funext ext".split())


class Rejected(ValueError):
    pass


def _check(condition):
    if not condition:
        raise Rejected


def _tokens(text):
    _check(not any(fragment in text for fragment in ("--", "/-", "-/", "<;>")))
    result = []
    offset = 0
    while offset < len(text):
        if text[offset] == " ":
            offset += 1
            continue
        match = TOKEN.match(text, offset)
        _check(match is not None)
        result.append(match.group())
        offset = match.end()
    _check(result and len(result) <= 1024)
    return result


def _binder(name):
    _check(NAME.fullmatch(name) and name not in ("have", "hiding"))
    return name


def _term(tokens, names):
    """Positive term vocabulary, balanced delimiters and local binder scope."""
    _check(tokens)
    local = set(names)
    closing = {"(": ")", "[": "]", "⟨": "⟩"}
    stack = []
    binding = False
    for token in tokens:
        if token in closing:
            stack.append(closing[token])
            _check(len(stack) <= 32)
        elif token in closing.values():
            _check(stack and stack.pop() == token)
        elif token in BIND:
            binding = True
        elif token in (":", ",", "∈", "in", "=>", "↦"):
            binding = False
        elif binding and token[0].isascii() and token[0].isalpha():
            local.add(_binder(token))
        elif token in CONSTANTS or token in local or token.isdecimal():
            continue
        elif token[0].isascii() and token[0].isalpha():
            head, *tail = token.split(".")
            _check(head in local and tail and all(t in METHODS for t in tail))
        else:
            _check(token != ":=")
    _check(not stack and not binding)


def _declaration(statement):
    tokens = _tokens(statement)
    _check(tokens[:2] == ["theorem", "candidate"] and tokens[-2:] == [":=", "by"])
    names = set()
    i = 2
    while i < len(tokens) and tokens[i] == "(":
        i += 1
        start = i
        while i < len(tokens) and tokens[i] != ":":
            _binder(tokens[i])
            i += 1
        variables = tokens[start:i]
        _check(variables and i < len(tokens))
        i += 1
        start, depth = i, 1
        while i < len(tokens) and depth:
            depth += (tokens[i] == "(") - (tokens[i] == ")")
            i += 1
        _check(not depth)
        _term(tokens[start:i-1], names)
        names.update(variables)
    _check(i < len(tokens) and tokens[i] == ":")
    _term(tokens[i+1:-2], names)
    return names


def _tactic(line, names, nested=False):
    if line.startswith("· "):
        line = line[2:].lstrip(" ")
    first, *args = _tokens(line)
    if first in SIMPLE:
        _check(not args)
    elif first in INTRO:
        _check(args or first == "ext")
        names.update(_binder(t) for t in args)
    elif first in TERMS:
        _term(args, names)
    elif first in REDUCE:
        if "at" in args:
            index = args.index("at")
            places, args = args[index+1:], args[:index]
            _check(places == ["*"] or (places and all(t in names for t in places)))
        if args and args[0] == "only" and first in ("simp", "simp_all"):
            args = args[1:]
        _check(first != "rw" or args)
        if args:
            _check(args[0] == "[" and args[-1] == "]")
            _term(args, names)
    elif first == "have" and not nested:
        _check(len(args) >= 3 and ":=" in args)
        name = _binder(args[0])
        index = args.index(":=")
        if index > 1:
            _check(args[1] == ":")
            _term(args[2:index], names)
        proof = args[index+1:]
        if proof[:1] == ["by"]:
            if len(proof) > 1:
                _tactic(" ".join(proof[1:]), names.copy(), nested=True)
        else:
            _term(proof, names)
        names.add(name)
    else:
        raise Rejected


def _prepare(source):
    _check(type(source) is str and 0 < len(source) <= MAX_SOURCE)
    _check(len(source.encode("utf-8")) <= MAX_SOURCE and all(c == "\n" or c.isprintable() for c in source))
    lines = source.rstrip("\n").split("\n")
    _check(3 <= len(lines) <= 180 and lines[0] == "import Mathlib")
    _check(all(len(line) <= 1200 and all(c == " " or not c.isspace() for c in line) for line in lines))
    end = next((i for i, text in enumerate(lines) if re.search(r":= +by *$", text)), None)
    _check(end is not None and end + 1 < len(lines))
    # Collapse the declaration into a single command. No input controls the layout
    # of top-level commands; every proof line must be an indented tactic.
    statement = " ".join(line.strip(" ") for line in lines[1:end+1]).strip()
    names = _declaration(statement)
    for line in lines[end+1:]:
        if not line.strip():
            continue
        _check(line.startswith("  "))
        _tactic(line.strip(" "), names)
    _check(lines[-1].strip())
    body = "\n".join(lines[end+1:])
    text = ("import Mathlib\nset_option autoImplicit false\nset_option linter.unusedVariables false\n"
            + statement + "\n" + body + "\n#print axioms candidate\n")
    return text.encode("utf-8"), end


def validate(source):
    try:
        _prepare(source)
        return True
    except (Rejected, UnicodeError):
        return False


def _trusted(path):
    if path.resolve(strict=True) != path:
        raise PermissionError
    for part in (path, *path.parents):
        info = part.stat()
        if info.st_uid or info.st_mode & 0o022:
            raise PermissionError
    return str(path)


def _command(root):
    # This checker may never run under the provisioning account or a login user.
    user = pwd.getpwnam("analysis")
    if (os.uname().machine != "x86_64" or os.getuid() != user.pw_uid or os.geteuid() != user.pw_uid
            or user.pw_uid == 0 or user.pw_gid == 0 or os.getegid() != user.pw_gid
            or set(os.getgroups()) - {user.pw_gid} or Path(root) != WORK
            or WORK.resolve(strict=True) != WORK or WORK.stat().st_uid != user.pw_uid
            or stat.S_IMODE(WORK.stat().st_mode) != 0o700):
        raise PermissionError
    prlimit, bwrap = Path("/usr/bin/prlimit"), Path("/usr/bin/bwrap")
    if any(p.stat().st_mode & (stat.S_ISUID | stat.S_ISGID) for p in (prlimit,bwrap)):
        raise PermissionError
    args = [_trusted(prlimit), "--cpu=60", "--as=12884901888", "--core=0", "--nproc=128",
            "--nofile=512", "--fsize="+str(MAX_LOG), "--", _trusted(bwrap),
            "--unshare-user", "--unshare-pid", "--unshare-uts", "--unshare-ipc", "--unshare-net",
            "--disable-userns", "--cap-drop", "ALL", "--die-with-parent", "--new-session",
            "--clearenv", "--dir", "/build", "--chdir", "/build",
            "--ro-bind", _trusted(BASE/"lean/bin/lean"), "/lean/bin/lean",
            "--ro-bind", _trusted(BASE/"lean/lib"), "/lean/lib",
            "--ro-bind-data", "@seed", "/dev/urandom"]
    # Lean and its loader consult both /proc/self/exe and /proc/<pid>/exe.
    # Only a namespace init and its child exist. Do not mount procfs.
    for pid in ("self", "1", "2"):
        args += ["--dir", "/proc/"+pid, "--symlink", "/lean/bin/lean", "/proc/"+pid+"/exe"]
    # The standard runtime linker can find these without /etc, /usr, /dev or a
    # real procfs. Neither the work root nor its sibling builds are mounted.
    for lib in ("/lib64/ld-linux-x86-64.so.2", *("/lib/x86_64-linux-gnu/"+name for name in (
            "libc.so.6", "libdl.so.2", "libm.so.6", "libpthread.so.0", "librt.so.1", "libgcc_s.so.1"))):
        args += ["--ro-bind", _trusted(Path(lib).resolve(strict=True)), lib]
    manifest = BASE/"lean-path"
    _trusted(manifest)
    roots = manifest.read_text("ascii").strip().split(":")
    if not 1 <= len(roots) <= 32 or str(BASE/"mathlib/.lake/build/lib/lean") not in roots:
        raise PermissionError
    _trusted(BASE/"mathlib/.lake/build/lib/lean/Mathlib.olean")
    search = []
    for i, item in enumerate(roots):
        if item == str(BASE/"lean/lib/lean"):
            continue
        if not re.fullmatch(r"/srv/analysis/mathlib/(?:\.lake/packages/[A-Za-z0-9_-]+/)?\.lake/build/lib/lean", item):
            raise PermissionError
        dest = f"/modules/{i}"
        args += ["--ro-bind", _trusted(Path(item)), dest]
        search.append(dest)
    return args + ["--setenv", "LEAN_SYSROOT", "/lean",
                   "--setenv", "LEAN_PATH", ":".join(search + ["/lean/lib/lean"]),
                   "--setenv", "LEAN_NUM_THREADS", "1", "--remount-ro", "/",
                   "--", "/lean/bin/lean", "--stdin", "--json", "-j1", "-DmaxHeartbeats=800000"]


def _build(args, data, root):
    with (tempfile.TemporaryDirectory(dir=root) as scratch,
          tempfile.TemporaryFile(dir=scratch) as log, tempfile.TemporaryFile(dir=scratch) as seed):
        # Lean initializes its RNG before elaboration. Supply finite fresh bytes
        # instead of exposing host devices or mounting /dev.
        seed.write(os.urandom(65536))
        seed.seek(0)
        command = [str(seed.fileno()) if arg == "@seed" else arg for arg in args]
        proc = subprocess.run(command, cwd=scratch, env={}, input=data, stdout=log,
                              stderr=subprocess.STDOUT, close_fds=True, pass_fds=(seed.fileno(),),
                              timeout=90, check=False)
        log.seek(0)
        return proc.returncode, log.read(MAX_LOG + 1)


def _diagnostic(message, end):
    text = str(message.get("data", "")).casefold()
    kind = "compile_error"
    for key, phrases in (
        ("unknown_name", ("unknown identifier", "unknown constant", "invalid field", "unknown tactic")),
        ("syntax", ("unexpected token", "expected token", "unexpected identifier", "unexpected end")),
        ("type_mismatch", ("type mismatch", "failed to synthesize", "function expected")),
        ("unsolved_goals", ("unsolved goals",)),
        ("resource_limit", ("heartbeat", "timeout", "memory", "stack overflow")),
        ("tactic_failed", ("tactic", "failed to prove")),
    ):
        if any(word in text for word in phrases):
            kind = key
            break
    pos = message.get("pos")
    if isinstance(pos, dict):
        line, col = pos.get("line"), pos.get("column")
        if type(line) is int and type(col) is int and 4 <= line <= 184 and 0 <= col <= MAX_SOURCE:
            # The validated, possibly multiline declaration is compiled as line 4.
            if line == 4:
                return kind + " 2:0"
            return f"{kind} {line+end-3}:{col}"
    return kind


def _inspect(code, raw, end, last):
    if len(raw) >= MAX_LOG:
        return "compile_error", "resource_limit", []
    try:
        messages = [json.loads(line) for line in raw.splitlines()]
    except (ValueError, RecursionError):
        return "sandbox_unavailable", "", []
    if not messages or any(not isinstance(m, dict) or m.get("fileName") != "<stdin>" for m in messages):
        return "sandbox_unavailable", "", []
    for message in messages:
        if message.get("severity") in ("error", "warning"):
            return "compile_error", _diagnostic(message, end), []
    if code or len(messages) != 1 or messages[0].get("severity") != "information":
        return "compile_error", "compile_error", []
    result = messages[0]
    if result.get("pos") != {"line": last, "column": 0} or type(result.get("data")) is not str:
        return "axioms", "", []
    text = result["data"]
    if text == "'candidate' does not depend on any axioms":
        return "accepted", "", []
    match = re.fullmatch(r"'candidate' depends on axioms: \[([a-zA-Z.,\s]+)\]", text)
    if match:
        axioms = [x.strip() for x in match[1].split(",")]
        if len(set(axioms)) == len(axioms) and set(axioms) <= ALLOWED:
            return "accepted", "", sorted(axioms)
    return "axioms", "", []


def compile(source, work_root=WORK):
    """Check elaboration and axioms twice. The statement still needs independent review."""
    result = dict(ok=False, reason="invalid_source", diagnostic="unsupported",
                  builds=0, axioms=[], sha256="", theorem="candidate")
    if type(source) is not str:
        return result
    try:
        result["sha256"] = hashlib.sha256(source.encode("utf-8")).hexdigest()
        data, end = _prepare(source)
    except (Rejected, UnicodeError):
        return result
    result.update(reason="sandbox_unavailable", diagnostic="")
    try:
        args = _command(work_root)
        for i in range(2):
            code, log = _build(args, data, work_root)
            reason, detail, axioms = _inspect(code, log, end, data.count(b"\n"))
            if reason != "accepted":
                return dict(result, reason=reason, diagnostic=detail)
            if i and result["axioms"] != axioms:
                return dict(result, reason="inconsistent")
            result.update(builds=i+1, axioms=axioms)
    except subprocess.TimeoutExpired:
        return dict(result, reason="timeout")
    except (OSError, TypeError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError):
        return result
    return dict(result, reason="accepted", ok=True)
