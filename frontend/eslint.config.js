import js from '@eslint/js';
import tseslint from 'typescript-eslint';
export default tseslint.config(js.configs.recommended, ...tseslint.configs.recommended, {files:['**/*.{ts,tsx}'],languageOptions:{globals:{window:'readonly',document:'readonly',fetch:'readonly',sessionStorage:'readonly',URLSearchParams:'readonly',console:'readonly'}}});
