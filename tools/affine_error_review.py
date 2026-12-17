"""Independent mathematical review. No generated proof text is executed."""
TOPIC = "affine-error-review"
TITLE = "仿射证书误差下界 · 四项独立审查"
CAP = 18_880_000_000
FILE = "AFFINE_ERROR_TRIAL.md"
GOAL = ("原十题只按固定奇偶校验核对，未检查变动 x 的仿射覆盖界。"
        "四路并行检查证明义务，目标减少三次串行等待，无同题实测。任何反例立即停用相应推论。"
        "各请求一次，禁止自动采信。独立审查后仍需 Lean 完整验证。")
QUESTIONS = (
    "单证书界。Prove or refute that the sum over its accepted pairs of (-1)^(x dot y) is at most N for each certificate, with no rank restriction. Avoid choosing a basis if possible.",
    "逐点合并。Assuming the signed sum of each certificate is at most N, check the implication to the proposed theorem using only multiplicity on negatives. Is even D=0 allowed? Check the sign and factor of two.",
    "适用边界。Find the smallest positive dimension where the statement can fail if K is permitted to depend on x. Verify all counts including ambiguity and empty fibres.",
    "反例压力检验。Can D in the proposed theorem be replaced by the average multiplicity on the accepted union? Seek a family of certificates giving a strict violation under the stated fixed-subspace semantics or a proof.",
)


def review(index, response):
    return dict(passed=False, kind="argument", reason="审查意见仍需与 Lean 最终定理逐项核对")
