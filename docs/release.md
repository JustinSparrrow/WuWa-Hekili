# 发版流程与检查清单

面向 v3.x 的可复用发布流程。版本号只改 `build.bat` 顶部一处（`set VERSION=`），
其余版本信息（exe 属性、发布目录名、zip 名）由构建脚本自动派生。

---

## 1. 发版前

- [ ] `python -m unittest discover -s tests -p "test_*.py"` 全绿（构建脚本也会跑一遍，失败不出包）
- [ ] 更新 `CHANGELOG.md`：新增版本条目（修复 / 新增 / 数据 / 文档 / 已知限制）
- [ ] 核对 `README.md`：版本号、下载文件名、FAQ 是否与当前行为一致
- [ ] 数据已更新并提交：`data/combat.db`、`data/combat/*.json`、`data/configs/routines/`
- [ ] `git status` 干净（`data/user.db`、`config.json` 等隐私文件不得入库）
- [ ] 改 `build.bat` 的 `set VERSION=x.y.z`

## 2. 构建

```bat
set PYTHON_EXE=F:\anaconda\envs\wuwahekili\python.exe
build.bat
```

产物：`WuWa_Hekili_v<VERSION>\`（约 288 MB）与 `WuWa_Hekili_v<VERSION>_win64.zip`（约 123 MB）。

## 3. 验收（自动 + 人工）

构建脚本已自动完成：

- [x] 452 项回归测试门禁
- [x] 运行期资源完整性自检（data/combat、icons、轴编辑器前端、SQL、docs 配图、CHANGELOG）

人工再核一遍（本次 v3.0.1 的实测结果）：

- [x] exe 属性：`FileVersion = ProductVersion = 3.0.1`，`LegalCopyright` 与 LICENSE 一致
- [x] zip 内 `README.md` 引用的三张配图都存在（`docs/images/*.png`）
- [x] zip 内 `docs/build.md`、`docs/known-issues.md`、`CHANGELOG.md` 存在
- [x] `data/configs/routines/` 为最新样板轴
- [x] 记录 SHA-256（见下）
- [ ] 真机冒烟（可选）：解压 → 管理员运行 → 键位 → 打开沙盘 → 起身一条轴

## 4. 发布

```bash
git add README.md build.bat CHANGELOG.md pyproject.toml tools/build/make_version.py \
        docs/build.md docs/README.md data/combat.db
git commit -m "chore(release): v3.0.1 —— 珂莱塔重击修复、沙盘连续缩放、发布包补 docs"

git tag v3.0.1
git push origin main --tags
```

GitHub Release：

1. Tag 选 `v3.0.1`，标题 `v3.0.1`；
2. 上传 `WuWa_Hekili_v3.0.1_win64.zip`；
3. 描述粘贴下面「GitHub Release 文案」；
4. 附上 `SHA-256`，方便用户校验。

国内镜像：网盘同步同一 zip，并在简介里同时给出 GitHub 与网盘链接。

## 5. 本次构建记录（v3.0.1）

| 项目 | 值 |
|---|---|
| 构建时间 | 2026-12-05 14:00（Asia/Shanghai） |
| zip 大小 | 122.7 MB（1162 个文件） |
| zip SHA-256 | `43a109737ebb0449dc69c1a52e9c9ed4db16012158d5c05dd17dc65281a3bbcb` |
| exe SHA-256 | `8f6b8eee6c6d0372f6458d2adeaac7ba49f79c26959893d89235b6144d79695e` |
| 测试 | 452 项通过 |
| 签名 | 未签名（见下方待办） |

## 6. GitHub Release 文案（可直接粘贴）

```markdown
## v3.0.1

v3.0 之后的发布体检版：补齐发布包缺失的资源，修掉两个影响使用的 bug。

### 修复
- 珂莱塔「末路见行」曾被误判为共鸣技能（E），现按配表描述识别为重击并推断正确按键；
  打开旧轴时会按当前配表自动重判动作类型，不需要重新排轴。
- v3.0 发布包缺少 `docs/` 目录，README 图片全部无法显示；本版发布包附带配图与核心文档。

### 新增
- 合轴沙盘时间轴支持 0.1×–2× 连续缩放（以视口中心为锚点，刻度按像素自适应）。

### 数据与文档
- 配表更新至 3.8（61 角色 / 94 把可玩武器 / 187 声骸 / 37 套合鸣）。
- README 补充系统要求、UAC / 杀软提示、升级方式与 FAQ；新增 CHANGELOG。

### 已知限制（打包版）
- 暂不支持库街区账号同步与程序内一键更新（需源码版）。
- 未做数字签名，首次运行可能出现 SmartScreen / 杀软提示。

**SHA-256**：`43a109737ebb0449dc69c1a52e9c9ed4db16012158d5c05dd17dc65281a3bbcb`

仅供个人学习与游戏交流，严禁商业用途；不读取游戏内存、不注入游戏进程、不代打。
```

## 7. 仍未解决的发布阻塞项

| 优先级 | 事项 | 影响 |
|---|---|---|
| P0 | 打包版没有「一键更新」入口 | 游戏新版本后大众用户数据过期，只能等新发布包 |
| P0 | 打包版无法同步库街区账号 | 少掉「按我的练度算」这一核心卖点 |
| P1 | exe 未签名 + 强制管理员 | SmartScreen / 杀软误报，首次安装流失 |
| P1 | 高 DPI、暂停/跳过/校准热键缺失 | 2K/4K 用户与重度玩家体验受损 |
| P2 | 素材版权与官方接口风险 | 游戏图标随包分发、库街区短信登录，需在宣传口径上避雷 |
