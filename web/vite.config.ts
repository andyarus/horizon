import { readFileSync } from 'node:fs'
import { defineConfig, type Plugin } from 'vite'
import { viteSingleFile } from 'vite-plugin-singlefile'

// Retain notices with the actual HTML file, including portable builds.
function notices(): Plugin {
  const dependencies = [
    'react',
    'react-dom',
    'scheduler',
    'lucide-react',
    '@fontsource-variable/manrope',
    '@fontsource-variable/inter',
  ]
  const licenses = dependencies
    .map((name) => {
      const file = new URL('./node_modules/' + name + '/LICENSE', import.meta.url)
      return name + '\n' + readFileSync(file, 'utf-8')
    })
    .join('\n\n')
  return {
    name: 'third-party-notices',
    transformIndexHtml(html) {
      return html.replace('</body>', '<!--\n' + licenses + '\n-->\n</body>')
    },
  }
}

export default defineConfig(({ mode }) => ({
  base: './',
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  plugins: [notices(), mode === 'offline' && viteSingleFile()],
  build: {
    outDir: mode === 'offline' ? 'offline' : 'dist',
    // This application intentionally bundles binary originals for a fully offline demo.
    chunkSizeWarningLimit: 1600,
  },
}))
