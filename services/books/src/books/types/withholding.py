"""源泉徴収の見込みの型。"""

from service_platform.api import Output


class WithholdingGuess(Output):
    """請求の額と、引かれたと思われる源泉徴収税額。"""

    total_amount: int
    withholding_amount: int
