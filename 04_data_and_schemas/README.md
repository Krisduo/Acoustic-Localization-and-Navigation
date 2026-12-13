# 04_data_and_schemas

协议、标定、历史原始/派生数据与合成输入，严格区分证据等级。

代际：G1, G1→G2, G1→G2/SHARED_G4, G2, G2/SHARED_G4, G2/SPEC, G2→G3, G4。

状态：[FROZEN 冻结], [LEGACY 历史], [OUTPUT 产物]；LEGACY不等于已停用，FROZEN不等于已验证。

核心入口：
- 本目录是数据/证据容器，无可执行入口。

原件字节按根SHA256清单核验；生成的README不写入冻结包或固件内部。
