# Live2D 候选模型（本地自用）

2026-12-19 从公开 GitHub 仓库下载，只拷贝了模型文件，没有运行或引入这些项目的 TTS/LLM 代码。

## `amadeus_l_kurisu/`

- 来源：[cmh95209/Amadeus-L](https://github.com/cmh95209/Amadeus-L) 的 `frontend/public/live2d/kurisu/`。
- 12 个文件，约 1.56MiB；Cubism 3 `.moc3` + 1024 贴图 + `.model3.json`。
- 白大褂红莉栖造型；`idle / Tap / Pat / Poke / NeckTickle / BellyRub / Talk` 共 7 个动作，没有独立表情定义。
- 已声明口型参数：`ParamMouthOpenY`；眨眼：`ParamEyeROpen`。适合先用 `Talk` 动作叠加口型开合驱动。
- 来源与版权：项目声明角色形象属于原权利方，角色资产与语音仅供个人、非商业使用；模型/角色资产不在其 AGPL-3.0 代码许可覆盖范围内。用于个人桌宠可以，公开分发前需另行确认授权。

## `kurisu04/`

- 来源：[Linaqruf/kurisu-04](https://github.com/Linaqruf/kurisu-04) 的 `model/Kurisu04/`，作者 [@linaqruf_](https://x.com/linaqruf_) × Astra。
- 43 个模型文件 + 原 `LICENSE.md`，约 20.48MiB；Cubism 3 `.moc3` + 4096 贴图；26 个动作、10 个表情。
- 现代画风的全身红莉栖（棕色外套），**不是 Amadeus 界面造型**，但画质和表情动作丰富得多。
- 已声明口型参数：`ParamMouthOpenY`。授权：可免费使用、研究和修改；分享修改版需署名 `@linaqruf_`、保留 notice、不得转售；角色底层权利仍归原权利方。

两个模型都通过 `.model3.json` 引用完整性检查：没有缺失的 moc、贴图、动作或表情文件。渲染兼容性/最终观感还没有在当前桌宠壳里实机验证。
