import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import {viteSingleFile} from 'vite-plugin-singlefile';
import lessons from '../backend/app/curriculum_data/recipe-lessons.json';

export default defineConfig({
  plugins: [
    react(), tailwindcss(), viteSingleFile(),
    {
      name: 'native-curriculum-order',
      generateBundle() {
        this.emitFile({
          type: 'asset', fileName: 'lesson-order.json',
          source: JSON.stringify(lessons.map(lesson => lesson.id)) + '\n',
        });
      },
    },
  ],
  build: { outDir: '../flutter/assets/clarity', emptyOutDir: true },
});
