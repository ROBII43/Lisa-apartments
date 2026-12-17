CREATE DATABASE IF NOT EXISTS lisa_apartments CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE lisa_apartments;

CREATE TABLE IF NOT EXISTS admins (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(80) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role VARCHAR(30) NOT NULL DEFAULT 'super_admin',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS apartments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  description TEXT,
  price_per_night DECIMAL(10,2) NOT NULL DEFAULT 0,
  capacity INT NOT NULL DEFAULT 1,
  image_url TEXT,
  amenities TEXT,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  category_key VARCHAR(32) NULL,
  room_start INT NULL,
  room_end INT NULL,
  discount_enabled BOOLEAN NOT NULL DEFAULT FALSE,
  discount_type VARCHAR(20) NULL,
  discount_value DECIMAL(10,2) NOT NULL DEFAULT 0,
  discount_start_date DATE NULL,
  discount_end_date DATE NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY idx_apartments_category_key (category_key)
);

CREATE TABLE IF NOT EXISTS apartment_rooms (
  id INT AUTO_INCREMENT PRIMARY KEY,
  room_number INT NOT NULL UNIQUE,
  category_id INT NOT NULL,
  status ENUM('Available','Occupied','Reserved','Under maintenance','Inactive')
    NOT NULL DEFAULT 'Available',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_apartment_room_category
    FOREIGN KEY (category_id) REFERENCES apartments(id) ON DELETE RESTRICT,
  INDEX idx_apartment_rooms_category_status (category_id, status, room_number)
);

CREATE TABLE IF NOT EXISTS bookings (
  id INT AUTO_INCREMENT PRIMARY KEY,
  booking_reference VARCHAR(20) NOT NULL UNIQUE,
  guest_name VARCHAR(150) NOT NULL,
  guest_phone VARCHAR(40) NOT NULL,
  guest_email VARCHAR(150),
  apartment_id INT NULL,
  room_id INT NULL,
  check_in DATE NOT NULL,
  check_in_time TIME NULL,
  check_out DATE NOT NULL,
  check_out_time TIME NULL,
  guests INT NOT NULL DEFAULT 1,
  rooms_booked INT NOT NULL DEFAULT 1,
  nights INT NOT NULL DEFAULT 1,
  price_per_room_per_night DECIMAL(10,2) NULL,
  capacity_per_room INT NULL,
  notes TEXT,
  booking_value DECIMAL(10,2) NULL,
  original_booking_value DECIMAL(10,2) NULL,
  discount_amount DECIMAL(10,2) NULL,
  discounted_booking BOOLEAN NOT NULL DEFAULT FALSE,
  status ENUM('Pending','Confirmed','Approved','Rejected','Cancelled','Completed') NOT NULL DEFAULT 'Pending',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_booking_apartment FOREIGN KEY (apartment_id) REFERENCES apartments(id) ON DELETE SET NULL,
  CONSTRAINT fk_booking_room FOREIGN KEY (room_id) REFERENCES apartment_rooms(id) ON DELETE SET NULL,
  INDEX idx_booking_room_dates (room_id, status, check_in, check_out)
);

CREATE TABLE IF NOT EXISTS booking_rooms (
  booking_id INT NOT NULL,
  room_id INT NOT NULL,
  PRIMARY KEY (booking_id, room_id),
  INDEX idx_booking_rooms_room_booking (room_id, booking_id),
  CONSTRAINT fk_booking_rooms_booking
    FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
  CONSTRAINT fk_booking_rooms_room
    FOREIGN KEY (room_id) REFERENCES apartment_rooms(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS enquiries (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(150) NOT NULL,
  phone VARCHAR(40) NOT NULL,
  email VARCHAR(254) NULL,
  subject VARCHAR(255) NULL,
  message TEXT NOT NULL,
  category ENUM('contact','inquiry') NOT NULL DEFAULT 'contact',
  status ENUM('New','In Progress','Responded','Closed') NOT NULL DEFAULT 'New',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS booking_action_tokens (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  booking_id INT NOT NULL,
  action ENUM('approve','reject') NOT NULL,
  token_hash CHAR(64) NOT NULL UNIQUE,
  expires_at DATETIME NOT NULL,
  consumed_at DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_booking_action_expiry (booking_id, expires_at),
  CONSTRAINT fk_booking_action_booking
    FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS booking_status_history (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  booking_id INT NOT NULL,
  old_status VARCHAR(30) NULL,
  new_status VARCHAR(30) NOT NULL,
  actor_type VARCHAR(30) NOT NULL,
  actor_id INT NULL,
  reason TEXT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_booking_history_booking (booking_id, created_at),
  CONSTRAINT fk_booking_history_booking
    FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS email_logs (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  dedupe_key VARCHAR(255) NOT NULL UNIQUE,
  recipient VARCHAR(254) NOT NULL,
  reply_to_email VARCHAR(254) NULL,
  category VARCHAR(50) NOT NULL,
  related_ref VARCHAR(100) NULL,
  subject VARCHAR(255) NOT NULL,
  html_body MEDIUMTEXT NOT NULL,
  text_body MEDIUMTEXT NOT NULL,
  provider VARCHAR(30) NOT NULL DEFAULT 'smtp',
  provider_message_id VARCHAR(255) NULL,
  http_status_code SMALLINT UNSIGNED NULL,
  delivery_status VARCHAR(40) NULL,
  delivered_at DATETIME NULL,
  status ENUM('Sent','Failed','Pending Retry') NOT NULL DEFAULT 'Pending Retry',
  attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
  next_attempt_at DATETIME NULL,
  last_error TEXT NULL,
  sent_at DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX idx_email_logs_provider_message (provider, provider_message_id),
  INDEX idx_email_logs_retry (status, next_attempt_at, attempts),
  INDEX idx_email_logs_created (created_at)
);

CREATE TABLE IF NOT EXISTS email_test_rate_limits (
  admin_id INT PRIMARY KEY,
  window_started_at DATETIME NOT NULL,
  attempt_count TINYINT UNSIGNED NOT NULL DEFAULT 0,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS monthly_report_runs (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  period_start DATE NOT NULL,
  period_end DATE NOT NULL,
  status ENUM('Pending','Pending Retry','Sent','Failed') NOT NULL DEFAULT 'Pending',
  last_error TEXT NULL,
  started_at DATETIME NOT NULL,
  completed_at DATETIME NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_monthly_report_period (period_start, period_end)
);

CREATE TABLE IF NOT EXISTS background_task_locks (
  task_name VARCHAR(80) PRIMARY KEY,
  owner_token VARCHAR(64) NOT NULL,
  locked_until DATETIME NOT NULL,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS site_settings (
  setting_key VARCHAR(100) PRIMARY KEY,
  setting_value TEXT NOT NULL,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS faqs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  question VARCHAR(255) NOT NULL,
  answer TEXT NOT NULL,
  sort_order INT NOT NULL DEFAULT 0,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS site_images (
  id INT AUTO_INCREMENT PRIMARY KEY,
  section ENUM('hero','experience') NOT NULL,
  image_path VARCHAR(255) NOT NULL,
  public_id VARCHAR(255) NULL,
  sort_order INT NOT NULL DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_site_images_section_order (section, sort_order, id)
);

CREATE TABLE IF NOT EXISTS apartment_images (
  id INT AUTO_INCREMENT PRIMARY KEY,
  apartment_id INT NOT NULL,
  image_path VARCHAR(255) NOT NULL,
  public_id VARCHAR(255) NULL,
  sort_order INT NOT NULL DEFAULT 0,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  CONSTRAINT fk_apartment_image_apartment
    FOREIGN KEY (apartment_id) REFERENCES apartments(id) ON DELETE CASCADE,
  INDEX idx_apartment_images_order (apartment_id, sort_order, id)
);

CREATE TABLE IF NOT EXISTS system_logs (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  log_uuid CHAR(36) NOT NULL UNIQUE,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  level VARCHAR(16) NOT NULL DEFAULT 'INFO',
  category VARCHAR(50) NOT NULL,
  event VARCHAR(150) NOT NULL,
  description TEXT NULL,
  admin_id INT NULL,
  admin_username VARCHAR(80) NULL,
  related_ref VARCHAR(100) NULL,
  ip_address VARCHAR(45) NULL,
  correlation_id VARCHAR(64) NULL,
  success_status BOOLEAN NULL,
  error_details TEXT NULL,
  INDEX idx_system_logs_created (created_at),
  INDEX idx_system_logs_filter (category, level, created_at)
);

CREATE TABLE IF NOT EXISTS system_logs_archive LIKE system_logs;

CREATE TABLE IF NOT EXISTS audit_logs (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  actor_type VARCHAR(30) NOT NULL DEFAULT 'system',
  actor_id INT NULL,
  actor_name VARCHAR(150) NULL,
  action VARCHAR(150) NOT NULL,
  affected_module VARCHAR(80) NOT NULL,
  affected_record VARCHAR(150) NULL,
  previous_value MEDIUMTEXT NULL,
  new_value MEDIUMTEXT NULL,
  ip_address VARCHAR(45) NULL,
  correlation_id VARCHAR(64) NULL,
  success_status BOOLEAN NOT NULL DEFAULT TRUE,
  reference_id VARCHAR(100) NULL,
  INDEX idx_audit_logs_created (created_at),
  INDEX idx_audit_logs_filter (affected_module, action, created_at)
);

CREATE TABLE IF NOT EXISTS audit_logs_archive LIKE audit_logs;

CREATE TABLE IF NOT EXISTS ai_conversations (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  conversation_uuid CHAR(36) NOT NULL UNIQUE,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  status VARCHAR(30) NOT NULL DEFAULT 'active',
  inquiry_category VARCHAR(80) NULL,
  booking_started BOOLEAN NOT NULL DEFAULT FALSE,
  booking_draft MEDIUMTEXT NULL,
  booking_state MEDIUMTEXT NULL,
  inquiry_submitted BOOLEAN NOT NULL DEFAULT FALSE,
  escalated BOOLEAN NOT NULL DEFAULT FALSE,
  ai_error TEXT NULL,
  estimated_usage MEDIUMTEXT NULL,
  ip_address VARCHAR(45) NULL,
  INDEX idx_ai_conversations_created (created_at),
  INDEX idx_ai_conversations_status (status)
);

CREATE TABLE IF NOT EXISTS ai_messages (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  conversation_id BIGINT NOT NULL,
  role ENUM('customer','assistant','system') NOT NULL,
  message TEXT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_ai_messages_conversation (conversation_id, created_at),
  CONSTRAINT fk_ai_message_conversation
    FOREIGN KEY (conversation_id) REFERENCES ai_conversations(id) ON DELETE CASCADE
);
