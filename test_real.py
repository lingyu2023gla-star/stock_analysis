# test_real.py（验证完整链路：历史读取 → 分析 → 存库）
from dotenv import load_dotenv
from stock_analyst.core.analyzer import analyze_screenshot
from stock_analyst.storage.history import get_history_snippets
from stock_analyst.storage.database import save_analysis

SAVE_RESULT = False
USE_HISTORY = True

def format_price_point(p) -> str:
    if p.lower_price is not None and p.upper_price is not None:
        if abs(p.lower_price - p.upper_price) < 1e-9:
            zone = f"{p.lower_price:.2f}"
        else:
            zone = f"{p.lower_price:.2f}-{p.upper_price:.2f}"
    else:
        zone = p.price_zone or "未给出明确价格"

    parts = [f"[{p.action_type.value}] {zone}"]

    if p.reference_level:
        parts.append(f"参考：{p.reference_level}")

    if p.condition:
        parts.append(f"条件：{p.condition}")

    parts.append(f"理由：{p.rationale}")

    return "；".join(parts)

load_dotenv()

image_path = "test_chart.png"
ticker = "600980"

# 1. 读取历史
snippets = get_history_snippets(ticker)
if snippets:
    print(f"读取到 {len(snippets)} 条历史记录：")
    for s in snippets:
        print(f"  {s}")
else:
    print("暂无历史记录，首次分析")

print()

# 2. 分析
result = analyze_screenshot(image_path, ticker, history_snippets=snippets)

print(f"趋势：{result.forecast.direction.value}（置信度 {result.forecast.confidence:.0%}）")
print(f"判断依据：{result.forecast.reasoning}")

print("\n买入建议：")
for p in result.buy_points:
    print(f"  • {format_price_point(p)}")

print("\n卖出建议：")
for p in result.sell_points:
    print(f"  • {format_price_point(p)}")

print("\n识别信号：")
for s in result.signals:
    flag = "📈" if s.bullish else "📉"
    print(f"  {flag} {s.name}：{s.description}")

print("\n支撑位：")
for level in result.support_levels:
    zone = (
        f"{level.lower_price:.2f}-{level.upper_price:.2f}"
        if level.lower_price is not None and level.upper_price is not None
        else level.price_zone or "未给出明确价格"
    )
    print(f"  • {zone} | {level.reference or '未标明参考'} | {level.strength.value} — {level.rationale}")

print("\n压力位：")
for level in result.resistance_levels:
    zone = (
        f"{level.lower_price:.2f}-{level.upper_price:.2f}"
        if level.lower_price is not None and level.upper_price is not None
        else level.price_zone or "未给出明确价格"
    )
    print(f"  • {zone} | {level.reference or '未标明参考'} | {level.strength.value} — {level.rationale}")

print(f"当前价：{result.current_price if result.current_price is not None else '未识别'}")

print(f"\n综合总结：{result.summary}")

# 3. 存库
save_analysis(result)
print(f"\n✅ 已保存分析记录（id={result.id}）")

# 4. 进入对话模式
from stock_analyst.core.conversation import StockConversation, MAX_DIALOGUE_ROUNDS

conv = StockConversation(result)
print(f"\n进入对话模式（ticker={ticker}），输入 q 退出\n")

while True:
    try:
        user_input = input("你：").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n退出对话。")
        break

    if user_input.lower() in ("q", "quit", "exit"):
        break
    if not user_input:
        continue

    reply = conv.chat(user_input)
    print(f"\nAI：{reply}\n")
    print(f"[当前对话轮数：{conv.round_count} / {MAX_DIALOGUE_ROUNDS}]")