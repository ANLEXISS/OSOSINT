import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';

mkdirSync('public/pdf-resources', { recursive: true });
for (const name of ['cmaps', 'standard_fonts', 'wasm', 'LICENSE']) {
  cpSync('node_modules/pdfjs-dist/' + name, 'public/pdf-resources/' + name, { recursive: true });
}
const lock = JSON.parse(readFileSync('package-lock.json', 'utf8'));
const notices = ['OSINT Investigation Board — composants tiers\n'];
for (const [path, entry] of Object.entries(lock.packages)) {
  if (!path || entry.dev || !existsSync(path + '/package.json')) continue;
  const info = JSON.parse(readFileSync(path + '/package.json', 'utf8'));
  notices.push('\n' + info.name + ' ' + info.version + '\nLicence ' + info.license + '\n');
  for (const filename of readdirSync(path).filter(name => /^(license|licence|copying|notice)(\.|$)/i.test(name))) {
    notices.push(readFileSync(path + '/' + filename, 'utf8'));
  }
}
writeFileSync('public/THIRD-PARTY-NOTICES.txt', notices.join('\n'));
