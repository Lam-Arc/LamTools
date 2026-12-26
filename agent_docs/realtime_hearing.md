# 实时听觉接入说明

0.4.6 的实时会话在 begin 请求中设置 turns=true、boundarySource=stt_native_endpoint。普通听写保留原路径。语音引擎在有文字时通过 is_endpoint 发出一次提交和结束事件。尾部静音参数为 0.48 秒，不代表实际响应耗时。标点和说话人变化只影响显示及标注，停止时仅返回未提交的尾句。

speechNode.hearing 包含 start_ms、end_ms、boundary 和 spans。每段带原文、开始时间、role 和 confidence。各段原文拼接须与提交文字完全相等。offset 始终为原文字数。对话代理才渲染用户、其他人、未确定的标签。supported 表示窗口判断较一致，不能解读为已验证身份。旧的停止逻辑仍按原文处理。

Windows 用户目录 %LOCALAPPDATA%/Sunday/hearing-profile-v1 中使用 speaker-v1/speaker.onnx、cn_common.onnx 以及当前账户加密的 trial0.dat、trial1.dat、read0.dat、read1.dat。模型和个人参数独立放置，未注册时显示未确定。桌面请求 WebView 消回声。PlaybackReference 仅用于有同步播放参考的独立回放。

新增验证由 core/tests/test_hearing_live.py 及 core/ui/tests/windows-realtime-controller.test.ts 中 routes native hearing 用例覆盖。真实录音、模型和注册参数均不随源码提交。
