"""Atomic writes of model configuration; tolerate brief Windows sharing locks."""
import time

from lamtools_core.config.root import atomic_write_text


def write_model_config(path, text):
    for delay in (0.05, 0.10, 0.20, None):
        try:
            atomic_write_text(path, text)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33):
                raise
            if delay is None:
                raise ValueError("模型配置文件无法写入：文件正被占用或当前目录没有写入权限。请关闭占用程序后重试。") from error
            time.sleep(delay)
