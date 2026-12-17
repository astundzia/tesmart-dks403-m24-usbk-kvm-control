// SPDX-License-Identifier: MIT
'use strict'

const fs = require('node:fs/promises')
const path = require('node:path')
const { gzipSync, gunzipSync } = require('node:zlib')
const { buffer } = require('node:stream/consumers')
const esbuild = require('esbuild')
const tar = require('tar-stream')
const { validateManifest } = require('@companion-module/base/dist/manifest')

const root = path.resolve(__dirname, '..')
const read = (relative) => fs.readFile(path.resolve(root, relative))
const readTextNormalized = async (relative) =>
  Buffer.from((await read(relative)).toString('utf8').replace(/\r\n/g, '\n'), 'utf8')
const asJson = async (relative) => JSON.parse(await read(relative))

function deterministicGzip(bufferData) {
  const gz = gzipSync(bufferData, { level: 9 })
  // Canonicalize gzip header mtime (bytes 4..7 = 0) and OS byte (byte 9 = 0xff unknown)
  // so archives do not leak build host OS or timestamps.
  gz[4] = 0
  gz[5] = 0
  gz[6] = 0
  gz[7] = 0
  gz[9] = 0xff
  return gz
}

// Distribute the actual terms and copyright notices of the libraries used in
// main.cjs. Build tools such as esbuild do not ship in either archive.
async function thirdPartyNotices() {
  const { packages } = await asJson('package-lock.json')
  const notices = []
  for (const directory of Object.keys(packages).sort()) {
    if (!directory || packages[directory].dev) continue
    const pkg = await asJson(directory + '/package.json')
    if (packages[directory].version && pkg.version !== packages[directory].version) {
      throw new Error(`Installed ${pkg.name}@${pkg.version} does not match lockfile ${packages[directory].version}`)
    }
    const entries = await fs.readdir(path.join(root, directory), { withFileTypes: true })
    const noticeFiles = entries
      .filter((entry) => entry.isFile() && /^(?:licen[cs]e|copying|notice|copyright)/i.test(entry.name))
      .map((entry) => entry.name)
      .sort()
    const seenTexts = new Set()
    if (pkg.name === '@companion-module/base') {
      if (pkg.version !== '1.13.6') {
        throw new Error('Update scripts/base-license.txt for @companion-module/base@' + pkg.version)
      }
      // The 1.13.6 package declares MIT but omits a root license file. It also
      // contains a separately attributed implementation of debounce-fn.
      const baseText = (await fs.readFile(path.join(__dirname, 'base-license.txt'), 'utf8'))
        .replace(/\r\n/g, '\n')
        .trimEnd()
      notices.push(baseText)
      seenTexts.add(baseText)
      noticeFiles.push('lib/debounce-fn/license')
    }
    if (!noticeFiles.length) throw new Error('Missing license for ' + pkg.name)
    for (const name of noticeFiles) {
      const original = (await read(directory + '/' + name))
        .toString('utf8')
        .replace(/\r\n/g, '\n')
        .trimEnd()
      if (seenTexts.has(original)) continue
      seenTexts.add(original)
      notices.push(pkg.name + '@' + pkg.version + ' — ' + name + '\n\n' + original)
    }
  }
  return Buffer.from(notices.join('\n\n----------------------------------------\n\n') + '\n', 'utf8')
}

// Companion's single-module importer strips the first directory. Its offline
// bundle importer first looks for <id>/companion/manifest.json below './'.
async function makeArchive(files, moduleId, offline) {
  const pack = tar.pack()
  const contents = buffer(pack)
  const directories = new Set()
  const fixed = { uid: 0, gid: 0, mtime: new Date(0) }
  function directory(name) {
    if (directories.has(name)) return
    directories.add(name)
    pack.entry({ ...fixed, name, type: 'directory', mode: 0o755 })
  }

  const prefix = offline ? './' + moduleId + '/' : 'package/'
  if (offline) directory('./')
  directory(prefix)
  for (const [name, data] of [...files].sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)) {
    const parts = name.split('/')
    let parent = prefix
    for (const part of parts.slice(0, -1)) {
      parent += part + '/'
      directory(parent)
    }
    pack.entry({ ...fixed, name: prefix + name, type: 'file', mode: 0o644 }, data)
  }
  pack.finalize()
  return contents
}

async function build() {
  const args = process.argv.slice(2)
  const check = args.length === 1 && args[0] === '--check'
  if (args.length && !check) throw new Error('Usage: npm run build [-- --check]')
  const pkg = await asJson('package.json')
  const manifest = await asJson('companion/manifest.json')
  validateManifest(manifest, false)
  if (manifest.version !== pkg.version || manifest.runtime.apiVersion !== pkg.dependencies['@companion-module/base']) {
    throw new Error('The manifest must match the package and SDK versions.')
  }
  // Companion resolves this path from companion/manifest.json after import.
  const entrypoint = path.posix.join('companion', manifest.runtime.entrypoint)
  const js = await esbuild.build({
    absWorkingDir: root,
    entryPoints: ['src/main.js'],
    outfile: entrypoint,
    write: false,
    bundle: true,
    platform: 'node',
    format: 'cjs',
    target: 'node22',
    legalComments: 'eof',
  })
  const files = new Map([
    [entrypoint, Buffer.from(js.outputFiles[0].text.replace(/\r\n/g, '\n'), 'utf8')],
    ['companion/manifest.json', await readTextNormalized('companion/manifest.json')],
    ['companion/HELP.md', await readTextNormalized('companion/HELP.md')],
    ['python/bridge.py', await readTextNormalized('python/bridge.py')],
    ['python/standalone.py', await readTextNormalized('../src/kvmcontrol/standalone.py')],
    ['LICENSE', await readTextNormalized('../LICENSE')],
    ['THIRD-PARTY-NOTICES.txt', await thirdPartyNotices()],
  ])

  const out = path.join(root, 'releases')
  if (!check) await fs.mkdir(out, { recursive: true })
  for (const offline of [false, true]) {
    const suffix = offline ? '-offline-bundle.tar.gz' : '.tgz'
    const name = manifest.id + '-' + manifest.version + suffix
    const file = path.join(out, name)
    const expected = await makeArchive(files, manifest.id, offline)
    if (check) {
      // Compressors can write different deflate streams across zlib builds.
      const existing = gunzipSync(await fs.readFile(file))
      if (!expected.equals(existing)) throw new Error(name + ' is out of date. Run npm run build.')
      console.log('Verified releases/' + name)
    } else {
      await fs.writeFile(file, deterministicGzip(expected))
      console.log('releases/' + name)
    }
  }
}

build().catch((error) => { console.error(error); process.exitCode = 1 })
