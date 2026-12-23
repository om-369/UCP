import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Tests run in a simulated browser (jsdom). Coverage (npm run coverage) writes
// coverage/lcov.info, which SonarQube reads (see sonar-project.properties).
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    coverage: {
      provider: 'v8',
      reporter: ['text-summary', 'lcov'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/test/**', 'src/**/*.test.{ts,tsx}', 'src/main.tsx', 'src/vite-env.d.ts'],
    },
  },
})
