"""Keep the independent voice stop signal identical across recognition and delivery."""

import re

# Closed command vocabulary only for the independent Stop signal, not task authorization.
# An instruction ending “然后停手” stays part of the planned task.
STOP_ACTION = re.compile(
    r"^(?:请|现在|立刻|马上)?\s*(?:停|停手|停止(?:操作)?|停下(?:来)?|取消(?:操作|任务)?|别(?:再)?(?:按|动|继续)(?:了)?|"
    r"stop(?: now| the task)?|cancel(?: the task)?)\s*[，,。！.!]?\s*$",
    re.IGNORECASE,
)
