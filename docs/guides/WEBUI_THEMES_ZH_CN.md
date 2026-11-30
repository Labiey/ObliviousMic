# WebUI 主题包与外观自定义

在「设置与支持」的主题区域安装 ZIP 并选择主题。所选主题下方提供外观设置：

- 颜色：强调色、背景、正文、侧栏、卡片和边框。
- 布局排版：侧栏宽度、内容最大宽度、字号、字体、圆角、桌面卡片列数、控件高度和交互动画时长。
- 背景图片：选择该主题包 `assets/` 中的 PNG、JPEG 或 WebP 图片。
- 主题专属设置：由作者声明，界面自动生成对应的分组控件。

「跟随主题」表示使用主题原来的样式。调整后可以「预览修改」，取消预览或离开设置页恢复已保存的外观；「保存外观」才会持久保存。「恢复默认设置」先恢复表单，随后预览或保存。外观调整不影响音频会话。

每个主题独立保存外观，同一主题不同版本共享。升级时不再合法的设置会回到新版本默认值。设置位于数据目录 `themes-data/settings/{主题 ID}.json`，不写入安装包，也不跟随处理图。

## 制作主题包

ZIP 根目录直接包含文件，不要再套一层文件夹：

```text
obliviousmic.theme.json
style.css
settings.json   可选
LICENSE
NOTICE          可选
README.md       可选
assets/         可选，图片和 WOFF/WOFF2 字体
```

主题既可通过 CSS 调整整体布局，也可提供由用户调节的参数。参考 Halo 将设置声明与样式分开的设计，ObliviousMic 使用 JSON 定义表单，不直接导入 Halo 的 YAML 或网页模板。

```json
{
  "theme_api": 1,
  "id": "my-studio",
  "version": "1.0.0",
  "name": "My Studio",
  "display_names": { "zh-CN": "我的工作室", "en": "My Studio", "ja": "マイスタジオ" },
  "description": "A configurable studio theme",
  "author": "Your name",
  "license": "Apache-2.0",
  "style": "style.css",
  "mode": "light",
  "settings": "settings.json",
  "preview": "assets/preview.png"
}
```

`settings`、`preview`、`display_names`、`description` 均可省略。声明预览图时，将 PNG、JPEG、WebP 或通过几何校验的 SVG 一起打包到 `assets/`。`obmic-` 前缀保留给内置主题。[夜间主题的墨紫色彩构成](../design/INK_VIOLET_ZH_CN.md)

`settings.json` 示例：

```json
{
  "groups": [{
    "id": "decoration",
    "label": { "zh-CN": "装饰", "en": "Decoration", "ja": "装飾" },
    "fields": [{
      "id": "custom_shadow",
      "label": { "zh-CN": "阴影强度", "en": "Shadow opacity", "ja": "影の濃さ" },
      "type": "number",
      "variable": "--om-custom-shadow",
      "default": 0.15,
      "minimum": 0,
      "maximum": 0.5,
      "step": 0.01
    }]
  }]
}
```

`style.css` 使用该变量：

```css
[data-ui="installed-modules"] > .panel {
  box-shadow: 0 8px 24px rgb(0 0 0 / var(--om-custom-shadow, 0.15));
}
```

支持 `color`、`number`、`select`、`toggle`、`image`、`text`。颜色使用 HEX；数字可带 `px`、`rem`、`%`、`ms`；开关转换为 1/0；文本转换为 CSS 字符串，可用于伪元素的 `content`。图片只能选择包内图片。参数和 CSS 变量不可与框架内置项重名。

稳定的布局选择器包括 `[data-ui="sidebar"]`、`[data-ui="main"]`、`[data-ui="header"]`、`[data-ui="page-heading"]`、`[data-ui="installed-modules"]`、`[data-ui="graph-editor"]`、`[data-ui="graph-canvas"]`、`[data-ui="module-palette"]`、`[data-ui="theme-settings"]`。结合 CSS Grid、Flex 和 CSS 变量可以调整卡片排列、页眉、侧栏及画布装饰。保留窄屏适配和操作按钮的可见性。

完整示例在 `examples/themes/studio/`，包含日间配色、独立的阴影、不透明度、副标题、页眉装饰设置和 Apache-2.0 许可证。在项目根目录打包：

```powershell
Compress-Archive -Path .\examples\themes\studio\* -DestinationPath .\studio-theme.zip
```

如需多文件完整换肤，直接修改示例 CSS。CSS 中的 `url("assets/xxx.png")` 安装时会重写到校验后的本地资源地址；不支持外部 CSS 导入、远程资源或主题脚本。包必须包含所用资源的许可证和必要署名。

## 首次打开与刷新

正式构建的 WebUI 在 HTML 头部、基础样式之后加载当前主题及已保存的外观参数，浏览器在首次绘制前获得正确样式。无需等登录、监控数据或处理图接口。`appearance.css` 不缓存，避免继续显示旧选择。原始 Vite 开发服务器不经过 Python 的 HTML 注入逻辑，首屏行为请用 `npm run build` 后的框架服务验证。

主题配置设计参考：[Halo 设置选项](https://docs.halo.run/developer-guide/theme/settings/)、[Halo 主题目录](https://docs.halo.run/developer-guide/theme/structure/)。完整协议见 [WEBUI_THEMES_V1.md](../spec/WEBUI_THEMES_V1.md)。
