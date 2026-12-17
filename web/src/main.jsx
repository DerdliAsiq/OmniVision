import { render } from 'preact';
import '@fontsource/rajdhani/latin-400.css';
import '@fontsource/rajdhani/latin-ext-400.css';
import '@fontsource/rajdhani/latin-600.css';
import '@fontsource/rajdhani/latin-ext-600.css';
import '@fontsource/rajdhani/latin-700.css';
import '@fontsource/rajdhani/latin-ext-700.css';
import '@fontsource/share-tech-mono/latin-400.css';
import './theme.css';
import './app.css';
import { App } from './App';

render(<App />, document.getElementById('app'));
