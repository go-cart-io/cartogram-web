export class RequestError extends Error {
  constructor(
    message: string,
    public readonly causeCode: string
  ) {
    super(message)
  }
}

/**
 * HTTP contains some helper methods for making AJAX requests
 */
export default class HTTP {
  /**
   * Performs an HTTP GET request and returns a promise with the JSON/CSV value of the response
   * @param {string} url The URL of the GET request
   * @param {number} timeout The timeout, in seconds, of the GET request
   * @param {function} onprogress A function to be called when the request progress information is updated
   * @param {boolean} parse_json Whether to parse the response as JSON
   * @returns {Promise} A promise to the HTTP response
   */
  static get(
    url: string,
    timeout: number | null = null,
    onprogress: any = null,
    parse_json: boolean = true
  ): Promise<object | string> {
    return new Promise(function (resolve, reject) {
      const xhttp = new XMLHttpRequest()

      xhttp.onreadystatechange = function () {
        if (this.readyState == 4) {
          if (this.status == 200) {
            try {
              if (!parse_json) {
                resolve(this.response)
              } else {
                resolve(JSON.parse(this.responseText))
              }
            } catch (e) {
              console.log(e)
              console.log(this.responseText)
              reject(Error('Unable to parse output.'))
            }
          } else if (this.status == 429) {
            reject(Error('Too many requests within specify time. Please try again later.'))
          } else {
            console.log(url)
            reject(Error('Unable to fetch data from the server.'))
          }
        }
      }

      if (onprogress !== null) {
        xhttp.onprogress = onprogress
      }

      xhttp.ontimeout = function (e) {
        console.log(e)
        reject(Error('The request has timed out.'))
      }

      if (timeout !== null) {
        xhttp.timeout = timeout
      }

      xhttp.open('GET', url, true)
      xhttp.send()
    })
  }

  /**
   * Performs an HTTP POST request and returns a promise with the JSON value of the response
   * @param {string} url The URL of the POST request
   * @param {any} form_data The body or form data of the POST request
   * @param {Object} headers The headers of the POST request
   * @param {number} timeout The timeout, in milliseconds, of the GET request
   * @returns {Promise<Object|string>} A promise to the HTTP response
   */
  static post(
    url: string,
    form_data: any,
    headers: { [key: string]: any } = {},
    timeout: number = 180000 // 3 minutes
  ): Promise<object | string> {
    return new Promise(function (resolve, reject) {
      const xhttp = new XMLHttpRequest()

      xhttp.onreadystatechange = function () {
        if (this.readyState == 4 && this.status !== 0) {
          const stage = this.getResponseHeader('X-Generation-Stage') || 'request'
          if (this.status == 200) {
            try {
              resolve(JSON.parse(this.responseText))
            } catch (e) {
              console.log(e)
              console.log(this.responseText)
              reject(new RequestError('Unable to parse output.', 'request'))
            }
          } else if (this.status == 429) {
            reject(new RequestError('Too many requests. Please try again later.', 'rate_limit'))
          } else {
            try {
              const response = JSON.parse(this.responseText)
              const errorText = response.error
                ? response.error
                : 'Unable to fetch data from the server.'
              reject(new RequestError(errorText, stage))
            } catch (e) {
              console.error(e)
              console.log(this.responseText)
              const errorText = this.responseText.replace(/<\/?[^>]+(>|$)/g, '')
              reject(new RequestError(errorText, stage))
            }
          }
        }
      }

      xhttp.onerror = xhttp.onabort = () => reject(new RequestError('Request failed.', 'network'))
      xhttp.ontimeout = () => reject(new RequestError('The request has timed out.', 'timeout'))

      xhttp.open('POST', url, true)
      xhttp.timeout = timeout

      Object.keys(headers).forEach(function (key) {
        xhttp.setRequestHeader(key, headers[key])
      })

      xhttp.send(form_data)
    })
  }

  /**
   * Produces a www-form-urlencoded POST body from the given variables.
   * @param {Object.<string,string>} vars The variables to encode in the body
   * @returns {string}
   */
  static serializePostVariables(vars: { [key: string]: string }): string {
    let post_string = ''
    let first_entry = true

    Object.keys(vars).forEach(function (key) {
      post_string += (first_entry ? '' : '&') + key + '=' + encodeURIComponent(vars[key])
      first_entry = false
    })

    return post_string
  }

  /**
   * Generates a random string that can be used as a boundary in a multipart MIME post body.
   * @returns {string}
   */
  static generateMIMEBoundary(): string {
    let text = '---------'
    const possible = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'

    for (let i = 0; i < 25; i++)
      text += possible.charAt(Math.floor(Math.random() * possible.length))

    return text
  }
}
