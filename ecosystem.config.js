// ================================================================
// ecosystem.config.js  —  AI Employee Silver Tier
// PM2 process manager configuration
//
// Start:   pm2 start ecosystem.config.js
// Stop:    pm2 stop all
// Status:  pm2 status
// Logs:    pm2 logs
// Monitor: pm2 monit
// ================================================================

const BASE  = 'D:/Digital_FTEs/Silver Tier';
const VAULT = `${BASE}/AI_Employee_Vault`;
const LOGS  = `${BASE}/pm2-logs`;

// Shared env for all processes that touch Gmail
const commonEnv = {
  VAULT_PATH:    VAULT,
  PROJECT_ROOT:  BASE,
  GMAIL_CREDS:   `${BASE}/credentials.json`,
  GMAIL_TOKEN:   `${BASE}/token.json`,
  DRY_RUN:       'true',
};

module.exports = {
  apps: [

    // ------------------------------------------------------------------
    // 1. Orchestrator — master task processor (Read → Plan → Approve)
    // ------------------------------------------------------------------
    {
      name:               'orchestrator',
      script:             'orchestrator.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        true,
      watch:              false,
      max_memory_restart: '500M',
      restart_delay:      5000,
      env:                commonEnv,
      error_file:         `${LOGS}/orchestrator-error.log`,
      out_file:           `${LOGS}/orchestrator-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 2. Gmail Watcher — reads inbox every 120s, creates Needs_Action files
    // ------------------------------------------------------------------
    {
      name:               'gmail-watcher',
      script:             'gmail_watcher.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        true,
      watch:              false,
      max_memory_restart: '300M',
      restart_delay:      5000,
      env:                commonEnv,
      error_file:         `${LOGS}/gmail-error.log`,
      out_file:           `${LOGS}/gmail-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 3. WhatsApp Watcher — monitors WhatsApp Web via Playwright
    // ------------------------------------------------------------------
    {
      name:               'whatsapp-watcher',
      script:             'whatsapp_watcher.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        true,
      watch:              false,
      max_memory_restart: '600M',
      restart_delay:      10000,        // Playwright needs time to init
      env: {
        VAULT_PATH:             VAULT,
        PROJECT_ROOT:           BASE,
        WHATSAPP_SESSION_PATH:  `${BASE}/.whatsapp_session`,
        DRY_RUN:                'true',
      },
      error_file:         `${LOGS}/whatsapp-error.log`,
      out_file:           `${LOGS}/whatsapp-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 4. LinkedIn Watcher — monitors LinkedIn notifications via Playwright
    // ------------------------------------------------------------------
    {
      name:               'linkedin-watcher',
      script:             'linkedin_watcher.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        true,
      watch:              false,
      max_memory_restart: '600M',
      restart_delay:      10000,
      env: {
        VAULT_PATH:            VAULT,
        PROJECT_ROOT:          BASE,
        LINKEDIN_SESSION_PATH: `${BASE}/.linkedin_session`,
        LINKEDIN_EMAIL:        'ledtvimran1@gmail.com',
        DRY_RUN:               'true',
      },
      error_file:         `${LOGS}/linkedin-watcher-error.log`,
      out_file:           `${LOGS}/linkedin-watcher-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 5. File System Watcher — monitors Inbox/ for dropped files
    // ------------------------------------------------------------------
    {
      name:               'file-watcher',
      script:             'filesystem_watcher.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        true,
      watch:              false,
      max_memory_restart: '150M',
      restart_delay:      3000,
      env: {
        VAULT_PATH:  VAULT,
        PROJECT_ROOT: BASE,
        DRY_RUN:     'true',
      },
      error_file:         `${LOGS}/file-watcher-error.log`,
      out_file:           `${LOGS}/file-watcher-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 6. LinkedIn Poster — runs every 2 hours, posts drafts, then exits
    //    autorestart: false  ->  PM2 won't loop it; cron_restart fires it
    //    To go live: change LINKEDIN_DRY_RUN to 'false'
    // ------------------------------------------------------------------
    {
      name:               'linkedin-poster',
      script:             'linkedin_poster.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        false,
      watch:              false,
      max_memory_restart: '400M',
      cron_restart:       '0 */2 * * *',   // every 2 hours on the hour
      env: {
        VAULT_PATH:            VAULT,
        PROJECT_ROOT:          BASE,
        LINKEDIN_SESSION_PATH: `${BASE}/.linkedin_session`,
        LINKEDIN_EMAIL:        'ledtvimran1@gmail.com',
        LINKEDIN_DRY_RUN:      'true',      // set to 'false' when ready to post live
      },
      error_file:         `${LOGS}/linkedin-poster-error.log`,
      out_file:           `${LOGS}/linkedin-poster-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 7. Approval Handler — watches Pending_Approval / Approved / Rejected
    // ------------------------------------------------------------------
    {
      name:               'approval-handler',
      script:             'approval_handler.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        true,
      watch:              false,
      max_memory_restart: '200M',
      restart_delay:      5000,
      env: {
        VAULT_PATH:             VAULT,
        PROJECT_ROOT:           BASE,
        GMAIL_CREDS:            `${BASE}/credentials.json`,
        GMAIL_TOKEN:            `${BASE}/token.json`,
        WHATSAPP_SESSION_PATH:  `${BASE}/.whatsapp_session`,
        DRY_RUN:                'true',
      },
      error_file:         `${LOGS}/approval-error.log`,
      out_file:           `${LOGS}/approval-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

    // ------------------------------------------------------------------
    // 8. Daily Summary — generates Monday Morning CEO Briefing at 07:00
    //    autorestart: false  ->  runs once per cron trigger then exits
    // ------------------------------------------------------------------
    {
      name:               'daily-summary',
      script:             'daily_summary.py',
      interpreter:        'python',
      cwd:                BASE,
      instances:          1,
      autorestart:        false,
      watch:              false,
      max_memory_restart: '200M',
      cron_restart:       '0 7 * * *',     // every day at 07:00
      env:                commonEnv,
      error_file:         `${LOGS}/daily-summary-error.log`,
      out_file:           `${LOGS}/daily-summary-out.log`,
      log_date_format:    'YYYY-MM-DD HH:mm:ss',
    },

  ],
};
