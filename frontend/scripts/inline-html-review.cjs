const fs = require('fs')
const path = require('path')

const root = path.resolve(__dirname, '..')
const outputDir = path.join(root, 'html-review')
const mobileHtmlPath = path.join(outputDir, 'mobile.html')
const htmlPath = path.join(outputDir, 'index.html')
let html = fs.readFileSync(mobileHtmlPath, 'utf8')

const assetsDir = path.join(outputDir, 'assets')
const builtAssets = fs.existsSync(assetsDir)
  ? fs.readdirSync(assetsDir, { withFileTypes: true }).filter((entry) => entry.isFile()).map((entry) => entry.name)
  : []

function localizeBuiltAssetUrls(content) {
  let localized = content
  for (const file of builtAssets) {
    localized = localized.split(`./${file}`).join(`./assets/${file}`)
  }
  return localized
}

html = html.replace(/<link rel="stylesheet"[^>]*href="\.\/([^"]+\.css)"[^>]*>/g, (_match, file) => {
  const css = localizeBuiltAssetUrls(fs.readFileSync(path.join(outputDir, file), 'utf8'))
  return `<style>\n${css}\n</style>`
})

html = html.replace(/<script type="module"[^>]*src="\.\/([^"]+\.js)"[^>]*><\/script>/g, (_match, file) => {
  const js = localizeBuiltAssetUrls(fs.readFileSync(path.join(outputDir, file), 'utf8')).replace(/<\/script/gi, '<\\/script')
  return `<script type="module">\n${js}\n</script>`
})

// Relative review pages resolve repository public assets instead of the host root.
html = html.replace(/(["'(])\/assets\//g, '$1../public/assets/')

fs.writeFileSync(htmlPath, html, 'utf8')
fs.unlinkSync(mobileHtmlPath)

fs.writeFileSync(
  path.join(outputDir, 'README.md'),
  '# HTML 审查版\n\n直接双击 `index.html` 即可打开移动端审查版。主应用 CSS、JavaScript 和入口已内联；动态页面代码与组件图片保留在同目录 `assets/`，绘本图片与音频从 `../public/demo/` 相对加载。\n\n重新生成请运行：\n\n```powershell\nnpm run build:html-review\n```\n',
  'utf8',
)
function cleanTextFiles(directory) {
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const target = path.join(directory, entry.name)
    if (entry.isDirectory()) {
      cleanTextFiles(target)
    } else if (/\.(?:html|js|css|md|svg)$/i.test(entry.name)) {
      const text = fs.readFileSync(target, 'utf8')
      fs.writeFileSync(target, text.replace(/\r\n?/g, '\n').replace(/[ \t]+$/gm, ''), 'utf8')
    }
  }
}
cleanTextFiles(outputDir)
const finalHtml = fs.readFileSync(htmlPath, 'utf8')
fs.writeFileSync(htmlPath, finalHtml.replace(/\r\n?/g, '\n').replace(/[ \t]+$/gm, ''), 'utf8')
console.log('Inlined HTML review assets into', htmlPath)
