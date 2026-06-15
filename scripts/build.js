#!/usr/bin/env node
/**
 * Build pipeline. Cleans previous dist/output, then builds every workspace
 * package that exposes a `build` script (libs first), and finally packages
 * the extension as a zip.
 */
import chalk from 'chalk'
import { execSync } from 'child_process'
import { readFileSync } from 'fs'
import { dirname, join } from 'path'
import { fileURLToPath } from 'url'

import { parallelTask } from './parallel-task.js'

const rootDir = join(dirname(fileURLToPath(import.meta.url)), '..')
const rootPkg = JSON.parse(readFileSync(join(rootDir, 'package.json'), 'utf-8'))

// Step 1: cleanup
console.log(chalk.bgBlue.white.bold(' ▸ cleanup '))
execSync('npm run cleanup', { cwd: rootDir, stdio: 'inherit' })

// Step 2: build any package that exposes a `build` script (libs).
const libTasks = rootPkg.workspaces
	.map((ws) => {
		const dir = join(rootDir, ws)
		const pkg = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf-8'))
		return pkg.scripts?.build ? { label: pkg.name, command: 'npm run build', cwd: dir } : null
	})
	.filter(Boolean)

if (libTasks.length) {
	console.log(chalk.bgBlue.white.bold(' ▸ build libs '))
	await parallelTask(libTasks, { timeoutMs: 120_000 })
}

// Step 3: package the extension as a zip — depends on libs being built.
console.log(chalk.bgBlue.white.bold(' ▸ build extension '))
execSync('npm run zip', {
	cwd: join(rootDir, 'packages/extension'),
	stdio: 'inherit',
})
