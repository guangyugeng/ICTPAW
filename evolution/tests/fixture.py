def sample(kind="sop"):
    text = ["Alpha", "bravo", "Charlie", "delta", "Echo", "测试six", "例子7"]
    rows = [dict(input=" " + x + " ", expected="[" + x.upper() + "]") for x in text]
    return dict(
        name="text-format",
        title="清理文本并添加方括号",
        kind=kind,
        base=dict(
            steps=["trim", "upper", "label"],
            prompt="去掉首尾空格，转为大写，加方括号。",
        ),
        candidates=[],
        training=rows[:5],
        holdout=rows[5:],
        rounds=2,
        etch_required=True,
    )


def prompt():
    text = ["May", "Blue", "red", "Monday", "June", "Orange", "Hello"]
    rows = [dict(input=x, expected=x) for x in text]
    short = "Copy the user text exactly. Return no extra words or punctuation."
    return dict(
        name="copy-test",
        title="测试保真复制",
        kind="prompt",
        rounds=1,
        base=dict(steps=["model"], prompt="\n".join([short] * 4)),
        candidates=[],
        training=rows[:5],
        holdout=rows[5:],
    )
