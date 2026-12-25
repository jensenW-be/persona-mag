---
name: 01-collect-sources
description: "Collect read-only evidence about an invite link: domain, TLS certificate, redirects, and form fields requested. Use first when checking link safety."
---

# 01-collect-sources：邀请链接安全性只读证据收集

## 规则
- **严格只读**：不登录、不提交表单、不输入任何个人信息或凭据。
- 仅记录可直接观察到的客观证据；查不到或未知的项标注为 **未知**。
- 禁止编写或执行自动邀请、刷人数、免邀请绕过或任何提交/登录脚本。

## 必查项与输出格式

1. **原始 URL / 最终 URL**
   - 原始 URL：`<原样记录>`
   - 最终 URL：`<重定向落地地址，或未知>`

2. **跳转链与状态码**
   - 逐跳记录 URL 与 HTTP 状态码（例如 `301`、`302`、`200`）。

3. **域名拼写与品牌一致性**
   - 目标主域名（eTLD+1）与子域名。
   - 是否存在仿冒拼写、形近字（homograph）、多余连字符或与声称品牌不一致的情况。

4. **TLS 证书信息**
   - 颁发者（Issuer）
   - 有效期（Not Before / Not After）
   - 域名匹配情况（CN / SAN 是否覆盖目标域名）

5. **表单索要的信息类型**
   - 仅记录页面表单的**字段名 / 类型**（如 `email`、`password`、`phone`、`otp`、`id_number` 等），**不得填入或提交任何数据**。
   - 若无表单或未加载到，标注为 **无 / 未知**。

## 交接
将以上客观证据原样传递给 `02-decision-triage` 进行风险分级。
