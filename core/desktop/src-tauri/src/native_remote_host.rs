// user:“把你审查出的问题给处理掉”+(Core 和 P2P 使用同一个本机令牌，桌面可查询或结束实际远控)。
pub(crate) fn local_host_token() -> Result<&'static str, String> {
    static TOKEN: std::sync::OnceLock<Result<String, String>> = std::sync::OnceLock::new();
    TOKEN
        .get_or_init(|| {
            let mut bytes = [0; 32];
            getrandom::fill(&mut bytes).map_err(|_| "无法生成本机远控令牌".to_owned())?;
            Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
        })
        .as_ref()
        .map(String::as_str)
        .map_err(Clone::clone)
}

#[tauri::command]
pub async fn native_remote_desktop_host(
    state: tauri::State<'_, crate::BackendState>,
    id: Option<String>,
    allow: Option<bool>,
) -> Result<serde_json::Value, String> {
    let base = crate::get_api_base(state)?;
    let url = format!("{base}/api/core/native-remote-desktop/local");
    tauri::async_runtime::spawn_blocking(move || {
        let token = local_host_token()?;
        let agent = ureq::Agent::config_builder()
            .timeout_global(Some(std::time::Duration::from_secs(3)))
            .build()
            .new_agent();
        let response = match (id, allow) {
            (Some(id), Some(allow)) => agent.post(&url).header("X-Sunday-Local-Host", token)
                .send_json(serde_json::json!({"id": id, "allow": allow})),
            (None, None) => agent.get(&url).header("X-Sunday-Local-Host", token).call(),
            _ => return Err("远控授权参数不完整".to_owned()),
        };
        response.and_then(|mut reply| reply.body_mut().read_json())
            .map_err(|_| "本机远控状态不可用".to_owned())
    }).await.map_err(|_| "本机远控请求失败".to_owned())?
}

pub(crate) async fn pause_sharing(base: Result<String, String>) -> Result<bool, String> {
    let url = format!("{}/api/core/remote-desktop/host/revoke", base?);
    tauri::async_runtime::spawn_blocking(move || {
        let token = local_host_token()?;
        let agent = ureq::Agent::config_builder()
            .timeout_global(Some(std::time::Duration::from_secs(5)))
            .build()
            .new_agent();
        let value: serde_json::Value = agent.post(&url)
            .header("X-Sunday-Local-Host", token)
            .send_empty()
            .and_then(|mut response| response.body_mut().read_json())
            .map_err(|_| "未能暂停配对远控".to_owned())?;
        value["needsPasswordRotation"].as_bool()
            .ok_or_else(|| "本机远控没有返回暂停状态".to_owned())
    }).await.map_err(|_| "本机远控设置请求失败".to_owned())?
}
