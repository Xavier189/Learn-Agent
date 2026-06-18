/**
 * Captcha Solver - Node.js wrapper for captcha_ocr.py CLI.
 * Extracted from jd-yxka-outbound-seat-runner.js
 */

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

export function resolveOcrCliPath() {
  const localCandidate = path.join(__dirname, 'captcha_ocr.py');
  if (fs.existsSync(localCandidate)) return localCandidate;
  return '';
}

export function solveCaptchaViaCli(imagePath) {
  const ocrScript = resolveOcrCliPath();
  if (!ocrScript) throw new Error('captcha_ocr.py not found');
  const python = process.env.CALLCENTER_BOOTSTRAP_PYTHON
    || (process.platform === 'win32' && spawnSync('python3', ['--version'], { timeout: 3000 }).error ? 'python' : 'python3');
  const result = spawnSync(python, [ocrScript, imagePath], { timeout: 15000, encoding: 'utf-8' });
  if (result.status === 0 && result.stdout) {
    return result.stdout.trim();
  }
  return null;
}
