//! Native-only bridge for Sunday M APK updates. There is no URL, path or remote peer argument.
#[cfg(target_os = "android")]
mod platform {
    use jni::objects::{GlobalRef, JClass, JObject, JString, JValue};
    use jni::{JNIEnv, JavaVM};
    use std::sync::OnceLock;

    static BRIDGE: OnceLock<(JavaVM, GlobalRef)> = OnceLock::new();

    #[no_mangle]
    pub extern "system" fn Java_com_lamtools_sunday_core_AndroidUpdateBridge_nativeRegister(
        mut env: JNIEnv,
        _object: JObject,
    ) {
        if BRIDGE.get().is_some() {
            return;
        }
        if let (Ok(vm), Ok(class)) = (
            env.get_java_vm(),
            env.find_class("com/lamtools/sunday/core/AndroidUpdateBridge"),
        ) {
            if let Ok(class) = env.new_global_ref(class) {
                let _ = BRIDGE.set((vm, class));
            }
        }
    }

    pub fn request(operation: &str) -> Result<serde_json::Value, String> {
        const UNAVAILABLE: &str = "手机更新服务暂不可用。";
        let (vm, class) = BRIDGE.get().ok_or(UNAVAILABLE)?;
        let mut env = vm.attach_current_thread().map_err(|_| UNAVAILABLE)?;
        let input = env.new_string(operation).map_err(|_| UNAVAILABLE)?;
        let arg = JObject::from(input);
        let class: &JClass<'_> = class.as_obj().into();
        let response = env.call_static_method(
            class,
            "request",
            "(Ljava/lang/String;)Ljava/lang/String;",
            &[JValue::Object(&arg)],
        );
        let response = match response {
            Ok(value) => value.l().map_err(|_| UNAVAILABLE)?,
            Err(_) => {
                let _ = env.exception_clear();
                return Err(UNAVAILABLE.into());
            }
        };
        let response = JString::from(response);
        let text = env.get_string(&response).map_err(|_| UNAVAILABLE)?;
        let parsed = text.to_str().map_err(|_| UNAVAILABLE)?;
        serde_json::from_str(parsed).map_err(|_| UNAVAILABLE.into())
    }
}

#[tauri::command]
pub async fn android_update(operation: String) -> Result<serde_json::Value, String> {
    if !matches!(operation.as_str(), "check" | "download" | "status" | "cancel" | "install") {
        return Err("不支持的手机更新操作。".into());
    }
    #[cfg(target_os = "android")]
    {
        tauri::async_runtime::spawn_blocking(move || platform::request(&operation))
            .await
            .map_err(|_| "手机更新服务暂不可用。".to_owned())?
    }
    #[cfg(not(target_os = "android"))]
    {
        Err("此设备不支持手机安装包更新。".into())
    }
}
