// (首次配置和调用台按后端校验结果判断是否需要密钥，不把「免填」伪装成「已存」。)
export function credentialsConfigured(item?: { has_api_key?: boolean; key_optional?: boolean } | null): boolean {
  return item?.has_api_key === true || item?.key_optional === true
}
