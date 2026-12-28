"""簡易課税の計算のうち、税務署に確かめる点。作る側と受け取る側の、両方の画面で示す。"""

from closing_contract.model import ConsumptionTaxResult, RateTotals, SimplifiedTax


def simplified_tax_notices(result: ConsumptionTaxResult) -> list[str]:
    """扱いが出典から決まらない点。無ければ空。"""
    detail = result.simplified
    if detail is None:
        return []
    if _is_superseded(result, detail):
        return [
            "簡易課税の控除を、前の計算方法で求めた決算です。"
            "決算を締め直して取り込み直すと、消費税の税額が変わることがあります"
        ]
    if len({x.category for x in detail.categories}) <= 1:
        # 事業区分ごとの欄を書かず、使う率も 1 つに決まる
        return []
    notices = []
    if over := sorted({x.category for x in detail.categories if x.sales_amount < 0}):
        names = "、".join(f"第 {c} 種" for c in over)
        notices.append(
            f"{names}の事業で、返品や値引きが売上を超えています。"
            "その事業の税額を 0 円として、控除を計算しました。"
            "申告書の売上高と売上割合の欄の書き方が決まっていないので、税務署に確かめてください"
        )
    if rates := _recovery_only(result, detail):
        names = "と".join(f"{x.total_rate / 100:g}%" for x in rates)
        notices.append(
            f"売上が無く、貸倒れの回収だけがある税率（{names}）があります。"
            "事業区分が 2 つ以上あり、使うみなし仕入率が決まっていないので、"
            "原則の計算と、2 種類の事業で 75% 以上のときの計算では、この分の控除を 0 円に"
            "しています。税務署に確かめてください"
        )
    return notices


def _recovery_only(result: ConsumptionTaxResult, detail: SimplifiedTax) -> list[RateTotals]:
    """控除のもとになる税額が、貸倒れの回収だけの税率。"""
    sold = {(x.national_rate, x.total_rate) for x in detail.categories if x.tax_amount > 0}
    return [
        x
        for x in result.rates
        if x.recovery_amount > 0
        and x.credit_basis_amount > 0
        and (x.national_rate, x.total_rate) not in sold
        # 飲食料品の特例の税率では、全額を控除する
        and x.credit_amount < x.credit_basis_amount
    ]


def _is_superseded(result: ConsumptionTaxResult, detail: SimplifiedTax) -> bool:
    """超えた分を負のまま合計したか、1 つの事業区分の回収を控除しなかった決算か。"""
    return any(x.tax_amount < 0 for x in detail.categories) or (
        len({x.category for x in detail.categories}) == 1
        # 最も低いみなし仕入率の 40% でも、1 円以上になる額に限る
        and any(
            x.credit_amount == 0 and x.credit_basis_amount * 40 >= 100
            for x in _recovery_only(result, detail)
        )
    )
