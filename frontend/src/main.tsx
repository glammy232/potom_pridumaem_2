import {applyReducedMotion,readReducedMotion} from './motion';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import './styles.css';
import './banking.css';
import './spacing.css';
import './payscrow-refresh.css';
import './payscrow-motion.css';
import './payscrow-welcome.css';
import './payscrow-welcome.js';
import './payscrow-logo-pointer.js';

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);

applyReducedMotion(readReducedMotion());
