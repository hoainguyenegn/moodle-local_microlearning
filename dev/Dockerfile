FROM php:8.3-apache
RUN apt-get update && apt-get install -y --no-install-recommends libicu-dev libzip-dev libpng-dev libjpeg62-turbo-dev libfreetype6-dev libxml2-dev && docker-php-ext-configure gd --with-freetype --with-jpeg && docker-php-ext-install -j4 mysqli intl zip gd soap exif opcache && rm -rf /var/lib/apt/lists/*
RUN printf 'max_input_vars=5000\nmemory_limit=1024M\nupload_max_filesize=512M\npost_max_size=520M\n' > /usr/local/etc/php/conf.d/moodle.ini

# Moodle 5.3 serves only the public directory.
RUN sed -i 's|DocumentRoot /var/www/html|DocumentRoot /var/www/html/public|' /etc/apache2/sites-available/000-default.conf
