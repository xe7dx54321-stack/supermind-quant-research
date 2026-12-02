# 连接

- DOCUMENTED：官方 Skill 1.0 要求 Python 3.10+；`run.py` 是唯一入口，`JUPYTER_WORKDIR` 映射本地项目至远端。见官方 references/user_guide.md。
- VERIFIED（历史）：原项目通过受信任 CA 路径 `SSL_CERT_FILE=/etc/ssl/cert.pem` 解决代理证书验证；具体路径须在本机确认，不能禁用验证。来源：/Users/apple/Documents/Supermind/supermind_validation/SuperMind能力验证报告.md T01。
