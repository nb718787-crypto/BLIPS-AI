#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SH110X.h>

#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
#define OLED_SDA 8
#define OLED_SCL 9
#define SCREEN_ADDRESS 0x3C

Adafruit_SH1106G display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);

float curX = 0, curY = 0;
float targetX = 0, targetY = 0;
float eyeOpen = 1.0f;
float targetOpen = 1.0f;

int mood = 0;
unsigned long lastMoveTime = 0;
unsigned long nextMoveDelay = 1200;
unsigned long lastBlinkTime = 0;
unsigned long nextBlinkDelay = 3000;
unsigned long lastMoodTime = 0;

void drawEye(int centerX, int centerY, int w, int h, bool isLeft) {
  int currentH = max(2, (int)(h * eyeOpen));
  int topY = centerY - currentH / 2;
  int leftX = centerX - w / 2;
  int radius = min(8, currentH / 2);

  display.fillRoundRect(leftX, topY, w, currentH, radius, SH110X_WHITE);

  if (eyeOpen > 0.45f) {
    if (mood == 1) {
      display.fillCircle(centerX, centerY + h * 0.72f, w * 0.62f, SH110X_BLACK);
    } else if (mood == 2) {
      if (isLeft) {
        display.fillTriangle(leftX - 2, topY - 2, leftX + w + 2, topY - 2, leftX + w + 2, topY + 12, SH110X_BLACK);
      } else {
        display.fillTriangle(leftX - 2, topY - 2, leftX + w + 2, topY - 2, leftX - 2, topY + 12, SH110X_BLACK);
      }
    }
  }
}

void setup() {
  rgbLedWrite(48, 0, 0, 0);
  rgbLedWrite(38, 0, 0, 0);

  Serial.begin(115200);
  Wire.begin(OLED_SDA, OLED_SCL);
  Wire.setClock(400000);

  if (!display.begin(SCREEN_ADDRESS, true)) {
    Serial.println("SH1106 init failed! Check wiring.");
    while (true) delay(100);
  }
  display.clearDisplay();
  display.display();
}

void loop() {
  unsigned long now = millis();

  if (now - lastBlinkTime > nextBlinkDelay) {
    targetOpen = 0.0f;
    if (eyeOpen < 0.12f) {
      targetOpen = 1.0f;
      lastBlinkTime = now;
      nextBlinkDelay = random(2200, 5500);
    }
  }

  if (now - lastMoveTime > nextMoveDelay) {
    targetX = random(-14, 15);
    targetY = random(-8, 9);
    lastMoveTime = now;
    nextMoveDelay = random(700, 2200);
  }

  if (now - lastMoodTime > 6000) {
    mood = (mood + 1) % 3;
    lastMoodTime = now;
  }

  curX += (targetX - curX) * 0.22f;
  curY += (targetY - curY) * 0.22f;
  eyeOpen += (targetOpen - eyeOpen) * 0.45f;

  display.clearDisplay();
  drawEye(40 + (int)curX, 32 + (int)curY, 32, 38, true);
  drawEye(88 + (int)curX, 32 + (int)curY, 32, 38, false);
  display.display();

  delay(16);
}
